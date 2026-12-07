"""Publish immutable local compiler drafts; never touch canonical vault content.

A draft is a ChangeSet plus a hash-bound coverage report, stored as versioned envelopes
under XDG. Loading re-verifies every digest, blob size, report binding and version link.
``v1-06`` owns approval, live precondition checks, journaling and canonical application.
"""

from __future__ import annotations

from knot_base.application.compiler_cache import CompilerCache
from knot_base.application.compiler_lineage import evidence_mappings_for
from knot_base.domain.changes import (
    Archive,
    ChangeSet,
    Create,
    Operation,
    ProposalVersion,
    Replace,
    changeset_digest,
)
from knot_base.domain.compilation import (
    CompilationSnapshot,
    CoverageReport,
    DraftEnvelope,
    DraftOutcome,
    LoadedDraft,
    RenderDraft,
    coverage_report_hash,
)
from knot_base.domain.compilation_codec import (
    MAX_REPORT_JSON_BYTES,
    decode_envelope,
    encode_envelope,
    report_from_payload,
    report_to_payload,
)
from knot_base.domain.identity import CacheKey, ContentHash, NoteId, ProposalId, VaultRelativePath
from knot_base.domain.provenance import archive_path_for
from knot_base.domain.records import BlobRef
from knot_base.domain.results import Err, Issue, Ok, Result, err, ok

_HEAD = "compiler/draft/{proposal}/head"
_LOCK = "compiler/draft/{proposal}/lock"
_REPORT = "compiler/report/{hash}"
_MAX_VERSIONS = 64


def _head_key(proposal: ProposalId) -> CacheKey:
    return CacheKey(_HEAD.format(proposal=proposal))


def _lock_key(proposal: ProposalId) -> CacheKey:
    return CacheKey(_LOCK.format(proposal=proposal))


def _report_key(report_hash: ContentHash) -> CacheKey:
    return CacheKey(_REPORT.format(hash=report_hash.value))


def _manifest(render: RenderDraft) -> tuple[tuple[str, str], ...]:
    entries = [(f"{note.note_id}:{note.role}", ContentHash.of_bytes(note.raw).value) for note in render.outputs]
    if render.archive is not None:
        entries.append((f"{render.archive.note_id}:archive", ContentHash.of_bytes(render.archive.raw).value))
    return tuple(sorted(entries))


def _target_hash(snapshot: CompilationSnapshot, note_id: NoteId) -> ContentHash | None:
    for candidate_id, _path, _title, _aliases, raw_hash in snapshot.known_notes:
        if candidate_id == note_id:
            return raw_hash
    return None


def _blob_payload(blob: BlobRef) -> dict[str, object]:
    return {"key": str(blob.key), "hash": blob.content_hash.value, "size": blob.size}


def _parse_blob(value: object) -> Result[BlobRef]:
    if not isinstance(value, dict):
        return err("IO_FAILURE")
    key = value.get("key")
    digest = value.get("hash")
    size = value.get("size")
    if not isinstance(key, str) or not isinstance(digest, str) or type(size) is not int:
        return err("IO_FAILURE")
    try:
        return ok(BlobRef(key, ContentHash(digest), size))  # type: ignore[arg-type]
    except ValueError:
        return err("IO_FAILURE")


def _build_operations(
    snapshot: CompilationSnapshot,
    render: RenderDraft,
    cache: CompilerCache,
) -> Result[tuple[Operation, ...]]:
    operations: list[Operation] = []
    overview = render.outputs[0]
    overview_blob = cache.write_blob(overview.raw)
    if isinstance(overview_blob, Err):
        return overview_blob
    if render.archive is not None:
        if not overview.created or snapshot.path is None:
            return err("INTERNAL")
        operations.append(Create(target=overview.path, blob=overview_blob.value, note_id=overview.note_id))
        operations.append(
            Archive(
                source=snapshot.path,
                source_hash=snapshot.raw_hash,
                source_note_id=snapshot.note_id,
                target=render.archive.path,
            )
        )
    elif overview.created:
        operations.append(Create(target=overview.path, blob=overview_blob.value, note_id=overview.note_id))
    else:
        expected = _target_hash(snapshot, overview.note_id)
        if expected is None:
            return err("STALE_REVISION")
        operations.append(
            Replace(
                target=overview.path,
                expected_hash=expected,
                expected_note_id=overview.note_id,
                blob=overview_blob.value,
            )
        )
    for note in render.outputs[1:]:
        blob = cache.write_blob(note.raw)
        if isinstance(blob, Err):
            return blob
        if note.created:
            operations.append(Create(target=note.path, blob=blob.value, note_id=note.note_id))
        else:
            expected = _target_hash(snapshot, note.note_id)
            if expected is None:
                return err("STALE_REVISION")
            operations.append(
                Replace(
                    target=note.path,
                    expected_hash=expected,
                    expected_note_id=note.note_id,
                    blob=blob.value,
                )
            )
    original_target = archive_path_for(snapshot.raw_hash)
    if original_target not in snapshot.inventory_paths:
        original_blob = cache.write_blob(snapshot.raw)
        if isinstance(original_blob, Err):
            return original_blob
        operations.append(Create(artifact="original", target=original_target, blob=original_blob.value))
    return ok(tuple(operations))


def stage_compilation(
    snapshot: CompilationSnapshot,
    render: RenderDraft,
    coverage: CoverageReport,
    cache: CompilerCache,
    *,
    synthetic: bool = False,
) -> Result[DraftOutcome]:
    if coverage.status == "blocked":
        return ok(DraftOutcome(status="blocked", report=coverage))
    if render.no_change:
        return ok(DraftOutcome(status="no_changes", report=coverage))
    report_hash = coverage.report_hash or coverage_report_hash(coverage)
    operations_result = _build_operations(snapshot, render, cache)
    if isinstance(operations_result, Err):
        return operations_result
    operations = operations_result.value
    proposal_id = cache.stable_proposal_id(snapshot)
    manifest = _manifest(render)
    if not operations:
        return ok(DraftOutcome(status="no_changes", report=coverage))
    change = ChangeSet(
        schema_version=1,
        proposal_id=proposal_id,
        revision_number=1,
        base_revision=snapshot.revision,
        git_head=snapshot.git_head,
        policy_digest=snapshot.policy_digest,
        operations=operations,
        evidence_mappings=evidence_mappings_for(snapshot, coverage),
        issues=(
            *coverage.issues,
            Issue("COMPILER_REVIEW_MANIFEST", "info", report_hash.value),
        ),
    )
    digest = changeset_digest(change)
    report_payload = report_to_payload(coverage)
    report_written = cache.write_json(
        _report_key(report_hash),
        report_payload,
        max_bytes=MAX_REPORT_JSON_BYTES,
    )
    if isinstance(report_written, Err):
        return report_written
    try:
        with cache.lock(_lock_key(proposal_id)):
            head = cache.read_pointer(_head_key(proposal_id))
            if isinstance(head, Err):
                return head
            try:
                versions = _versions(head.value)
            except ValueError:
                return err("IO_FAILURE")
            for entry in reversed(versions):
                entry_digest = entry.get("digest")
                entry_version = entry.get("version")
                if entry_digest == digest.value and type(entry_version) is int:
                    blob = _parse_blob(entry.get("blob"))
                    if isinstance(blob, Err):
                        return blob
                    version = ProposalVersion(proposal_id, entry_version, digest)
                    return ok(DraftOutcome(status="draft", report=coverage, version=version, change=change))
            if len(versions) >= _MAX_VERSIONS:
                return err("INVALID_ARGUMENT")
            existing_numbers: list[int] = []
            for entry in versions:
                raw_number = entry.get("version")
                if isinstance(raw_number, int) and not isinstance(raw_number, bool):
                    existing_numbers.append(raw_number)
            version_number = max(existing_numbers, default=0) + 1
            previous = ContentHash(str(versions[-1]["digest"])) if versions else None
            envelope = DraftEnvelope(
                schema_version=1,
                version=_proposal_version(proposal_id, version_number, change),
                change=change,
                checkout_binding=snapshot.checkout_binding,
                retrieval_generation=snapshot.revision,
                snapshot_hash=snapshot.key.value,
                report_hash=report_hash,
                render_manifest=manifest,
                previous_version_digest=previous,
                synthetic=synthetic,
            )
            blob = cache.write_blob(encode_envelope(envelope))
            if isinstance(blob, Err):
                return blob
            versions.append(
                {
                    "version": version_number,
                    "digest": digest.value,
                    "blob": _blob_payload(blob.value),
                    "report": report_hash.value,
                }
            )
            payload = {
                "schema_version": 1,
                "proposal_id": str(proposal_id),
                "versions": versions,
            }
            written = cache.write_pointer(_head_key(proposal_id), payload)
            if isinstance(written, Err):
                reread = cache.read_pointer(_head_key(proposal_id))
                if not isinstance(reread, Ok) or reread.value is None:
                    return err("IO_FAILURE")
                if not _has_version(_versions(reread.value), version_number, digest):
                    return err("IO_FAILURE")
            return ok(
                DraftOutcome(
                    status="draft",
                    report=coverage,
                    version=envelope.version,
                    change=change,
                )
            )
    except BlockingIOError:
        return err("BUSY")
    except OSError:
        return err("IO_FAILURE")


def _proposal_version(
    proposal_id: ProposalId,
    version_number: int,
    change: ChangeSet,
) -> ProposalVersion:
    return ProposalVersion(proposal_id, version_number, changeset_digest(change))


def _versions(payload: dict[str, object] | None) -> list[dict[str, object]]:
    if payload is None:
        return []
    values = payload.get("versions")
    if not isinstance(values, list):
        raise ValueError("malformed draft head")
    return [value for value in values if isinstance(value, dict)]


def _has_version(versions: list[dict[str, object]], number: int, digest: ContentHash) -> bool:
    return any(entry.get("version") == number and entry.get("digest") == digest.value for entry in versions)


def load_compiler_draft(
    cache: CompilerCache,
    proposal_id: ProposalId,
    version_number: int | None = None,
) -> Result[LoadedDraft]:
    head = cache.read_pointer(_head_key(proposal_id))
    if isinstance(head, Err):
        return head
    if head.value is None:
        return err("NOT_FOUND")
    try:
        versions = _versions(head.value)
    except ValueError:
        return err("IO_FAILURE")
    if not versions:
        return err("NOT_FOUND")
    selected: dict[str, object] | None = None
    if version_number is None:
        selected = versions[-1]
    else:
        selected = next((entry for entry in versions if entry.get("version") == version_number), None)
    if selected is None:
        return err("NOT_FOUND")
    blob = _parse_blob(selected.get("blob"))
    if isinstance(blob, Err):
        return blob
    envelope_bytes = cache.read_blob(blob.value)
    if isinstance(envelope_bytes, Err):
        return envelope_bytes
    try:
        envelope = decode_envelope(envelope_bytes.value)
    except ValueError:
        return err("IO_FAILURE")
    if envelope.version.proposal_id != proposal_id:
        return err("IO_FAILURE")
    if version_number is not None and envelope.version.revision_number != version_number:
        return err("IO_FAILURE")
    report_raw = cache.read_json(_report_key(envelope.report_hash), limit=MAX_REPORT_JSON_BYTES)
    if isinstance(report_raw, Err):
        return report_raw
    if report_raw.value is None:
        return err("NOT_FOUND")
    try:
        report = report_from_payload(report_raw.value)
    except ValueError:
        return err("IO_FAILURE")
    if report.report_hash != envelope.report_hash or report.snapshot_key.value != envelope.snapshot_hash:
        return err("IO_FAILURE")
    for operation in envelope.change.operations:
        blob_ref = getattr(operation, "blob", None)
        if isinstance(blob_ref, BlobRef):
            verified = cache.read_blob(blob_ref)
            if isinstance(verified, Err):
                return verified
    return ok(LoadedDraft(envelope=envelope, report=report))


def draft_note(
    cache: CompilerCache,
    draft: LoadedDraft,
    note_id: NoteId,
) -> Result[tuple[VaultRelativePath, str, bytes]]:
    for operation in draft.envelope.change.operations:
        operation_note_id = (
            operation.note_id
            if isinstance(operation, Create)
            else operation.expected_note_id
            if isinstance(operation, Replace)
            else None
        )
        if isinstance(operation, (Create, Replace)) and operation_note_id == note_id:
            content = cache.read_blob(operation.blob)
            if isinstance(content, Err):
                return content
            return ok((operation.target, "note", content.value))
        if isinstance(operation, Archive) and operation.source_note_id == note_id:
            suffix = operation.source_hash.value
            for candidate in draft.envelope.change.operations:
                if (
                    isinstance(candidate, Create)
                    and candidate.artifact == "original"
                    and candidate.target.value.endswith(suffix)
                ):
                    content = cache.read_blob(candidate.blob)
                    if isinstance(content, Err):
                        return content
                    return ok((operation.target, "archive", content.value))
    return err("NOT_FOUND")


__all__ = ["draft_note", "load_compiler_draft", "stage_compilation"]
