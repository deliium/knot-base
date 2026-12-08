"""Publish immutable local compiler drafts; never touch canonical vault content.

A draft is a ChangeSet plus a hash-bound coverage report, stored as versioned envelopes
under XDG. Loading re-verifies every digest, blob size, report binding and version link.
``v1-06`` owns approval, live precondition checks, journaling and canonical application.
"""

from __future__ import annotations

from knot_base.application.compiler_cache import CompilerCache
from knot_base.application.compiler_lineage import evidence_mappings_for
from knot_base.application.compiler_materialization import PriorOutput
from knot_base.domain.changes import (
    Archive,
    ChangeSet,
    Create,
    Operation,
    ProposalVersion,
    PublishMetadata,
    Replace,
    changeset_digest,
)
from knot_base.domain.compilation import (
    COMPILER_VERSION,
    DRAFT_SCHEMA_VERSION,
    CompilationSnapshot,
    CoverageReport,
    DraftEnvelope,
    DraftOutcome,
    ExistingArticle,
    InferencePreview,
    LoadedDraft,
    OutputNote,
    RenderDraft,
    ReviewDecisionRecord,
    ReviewManifest,
    ReviewOutput,
    TopicDecision,
    coverage_report_hash,
    inventory_paths_digest,
    review_manifest_hash,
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
        archive = render.archive
        entries.append((f"{archive.note_id}:{archive.role}", ContentHash.of_bytes(archive.raw).value))
    return tuple(sorted(entries))


def _review_manifest(
    snapshot: CompilationSnapshot,
    render: RenderDraft,
    coverage: CoverageReport,
    *,
    report_hash: ContentHash,
    decisions: tuple[TopicDecision, ...] | None,
    inference: InferencePreview | None,
) -> ReviewManifest:
    outputs = [
        ReviewOutput(
            note_id=note.note_id,
            path=note.path,
            role=note.role,
            content_hash=ContentHash.of_bytes(note.raw),
            size=len(note.raw),
            created=note.created,
        )
        for note in render.outputs
    ]
    if render.archive is not None:
        outputs.append(
            ReviewOutput(
                note_id=render.archive.note_id,
                path=render.archive.path,
                role=render.archive.role,
                content_hash=ContentHash.of_bytes(render.archive.raw),
                size=len(render.archive.raw),
                created=render.archive.created,
            )
        )
    if decisions is None:
        decision_records: tuple[ReviewDecisionRecord, ...] = ()
    else:
        decision_records = tuple(
            ReviewDecisionRecord(
                action=decision.action,
                topic_key=decision.topic_key,
                target_note_id=decision.target_note_id,
                target_slot=decision.target_slot,
                reason=decision.reason,
                origin=decision.origin,
                status=decision.status,
                source_ordinals=decision.source_ordinals,
                evidence_ids=decision.evidence_ids,
            )
            for decision in decisions
        )
    if inference is None:
        inference_level = "none"
        inference_requests = 0
        inference_model_family = "none"
    else:
        inference_level = "suggestions"
        inference_requests = len(inference.attempts)
        inference_model_family = inference.profile
    input_kind = "existing" if isinstance(snapshot.input, ExistingArticle) else "source"
    manifest = ReviewManifest(
        schema_version=DRAFT_SCHEMA_VERSION,
        compiler_version=COMPILER_VERSION,
        parser_version=snapshot.parser_version,
        importer_version=snapshot.importer_version,
        input_kind=input_kind,
        input_note_id=snapshot.input.note_id if isinstance(snapshot.input, ExistingArticle) else None,
        input_identity_mode=snapshot.input.identity_mode if isinstance(snapshot.input, ExistingArticle) else None,
        input_source_id=None if isinstance(snapshot.input, ExistingArticle) else snapshot.input.source_id,
        subject_ref=snapshot.subject_ref,
        subject_path=snapshot.path,
        subject_hash=snapshot.raw_hash,
        snapshot_hash=snapshot.key.value,
        vault_revision=snapshot.revision,
        retrieval_generation=snapshot.retrieval_generation,
        inventory_digest=inventory_paths_digest(snapshot.inventory_paths),
        policy_digest=snapshot.policy_digest,
        git_head=snapshot.git_head,
        checkout_binding=snapshot.checkout_binding,
        assets=render.assets or snapshot.assets,
        outputs=tuple(outputs),
        decisions=decision_records,
        link_migrations=render.link_migrations,
        report_hash=report_hash,
        inference_level=inference_level,
        inference_requests=inference_requests,
        inference_model_family=inference_model_family,
        manifest_hash=ContentHash("0" * 64),
    )
    return ReviewManifest(
        schema_version=manifest.schema_version,
        compiler_version=manifest.compiler_version,
        parser_version=manifest.parser_version,
        importer_version=manifest.importer_version,
        input_kind=manifest.input_kind,
        input_note_id=manifest.input_note_id,
        input_identity_mode=manifest.input_identity_mode,
        input_source_id=manifest.input_source_id,
        subject_ref=manifest.subject_ref,
        subject_path=manifest.subject_path,
        subject_hash=manifest.subject_hash,
        snapshot_hash=manifest.snapshot_hash,
        vault_revision=manifest.vault_revision,
        retrieval_generation=manifest.retrieval_generation,
        inventory_digest=manifest.inventory_digest,
        policy_digest=manifest.policy_digest,
        git_head=manifest.git_head,
        checkout_binding=manifest.checkout_binding,
        assets=manifest.assets,
        outputs=manifest.outputs,
        decisions=manifest.decisions,
        link_migrations=manifest.link_migrations,
        report_hash=manifest.report_hash,
        inference_level=manifest.inference_level,
        inference_requests=manifest.inference_requests,
        inference_model_family=manifest.inference_model_family,
        manifest_hash=review_manifest_hash(manifest),
    )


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
    *,
    prior_outputs: tuple[PriorOutput, ...] = (),
    lineage_records: tuple[tuple[VaultRelativePath, bytes], ...] = (),
) -> Result[tuple[Operation, ...]]:
    operations: list[Operation] = []
    prior_by_note = {item.note_id: item for item in prior_outputs}
    overview = render.outputs[0]
    source_changed = render.archive is not None
    if render.archive is not None:
        if not overview.created or snapshot.path is None:
            return err("INTERNAL")
        blob = cache.write_blob(overview.raw)
        if isinstance(blob, Err):
            return blob
        operations.append(Create(target=overview.path, blob=blob.value, note_id=overview.note_id))
        operations.append(
            Archive(
                source=snapshot.path,
                source_hash=snapshot.raw_hash,
                source_note_id=snapshot.note_id,
                target=render.archive.path,
            )
        )
    else:
        added = _note_operation(snapshot, overview, cache, prior_by_note)
        if isinstance(added, Err):
            return added
        if added.value is not None:
            operations.append(added.value)
            if isinstance(added.value, Create) and snapshot.note_id is None:
                source_changed = True
            elif isinstance(added.value, Replace) and snapshot.path is not None:
                source_changed = added.value.target == snapshot.path
    for note in render.outputs[1:]:
        added = _note_operation(snapshot, note, cache, prior_by_note)
        if isinstance(added, Err):
            return added
        if added.value is not None:
            operations.append(added.value)
    original_target = archive_path_for(snapshot.raw_hash)
    if source_changed and original_target not in snapshot.inventory_paths:
        original_blob = cache.write_blob(snapshot.raw)
        if isinstance(original_blob, Err):
            return original_blob
        operations.append(Create(artifact="original", target=original_target, blob=original_blob.value))
    for path, content in lineage_records:
        blob = cache.write_blob(content)
        if isinstance(blob, Err):
            return blob
        operations.append(PublishMetadata(target=path, blob=blob.value))
    return ok(tuple(operations))


def _note_operation(
    snapshot: CompilationSnapshot,
    note: OutputNote,
    cache: CompilerCache,
    prior_by_note: dict[NoteId, PriorOutput],
) -> Result[Operation | None]:
    prior = prior_by_note.get(note.note_id)
    if prior is not None:
        if ContentHash.of_bytes(note.raw) == prior.content_hash:
            return ok(None)
        if note.note_id == snapshot.note_id and snapshot.raw_hash == prior.content_hash:
            # The source is exactly the last approved overview. Do not rewrite it just
            # because re-rendering adds an equivalent generated link annotation.
            return ok(None)
        if note.path != prior.path:
            return err("DESTINATION_CONFLICT")
        blob = cache.write_blob(note.raw)
        if isinstance(blob, Err):
            return blob
        return ok(
            Replace(
                target=note.path,
                expected_hash=prior.content_hash,
                expected_note_id=note.note_id,
                blob=blob.value,
            )
        )
    if note.created:
        blob = cache.write_blob(note.raw)
        if isinstance(blob, Err):
            return blob
        return ok(Create(target=note.path, blob=blob.value, note_id=note.note_id))
    expected = _target_hash(snapshot, note.note_id)
    if expected is None:
        return err("STALE_REVISION")
    if expected == ContentHash.of_bytes(note.raw):
        return ok(None)
    blob = cache.write_blob(note.raw)
    if isinstance(blob, Err):
        return blob
    return ok(
        Replace(
            target=note.path,
            expected_hash=expected,
            expected_note_id=note.note_id,
            blob=blob.value,
        )
    )


def stage_compilation(
    snapshot: CompilationSnapshot,
    render: RenderDraft,
    coverage: CoverageReport,
    cache: CompilerCache,
    *,
    decisions: tuple[TopicDecision, ...] | None = None,
    inference: InferencePreview | None = None,
    synthetic: bool = False,
    prior_outputs: tuple[PriorOutput, ...] = (),
    lineage_records: tuple[tuple[VaultRelativePath, bytes], ...] = (),
) -> Result[DraftOutcome]:
    if coverage.status == "blocked":
        return ok(DraftOutcome(status="blocked", report=coverage))
    if render.no_change:
        return ok(DraftOutcome(status="no_changes", report=coverage))
    report_hash = coverage.report_hash or coverage_report_hash(coverage)
    operations_result = _build_operations(
        snapshot,
        render,
        cache,
        prior_outputs=prior_outputs,
        lineage_records=lineage_records,
    )
    if isinstance(operations_result, Err):
        return operations_result
    operations = operations_result.value
    if not operations:
        return ok(DraftOutcome(status="no_changes", report=coverage))
    proposal_id = cache.stable_proposal_id(snapshot)
    manifest = _manifest(render)
    review_manifest = _review_manifest(
        snapshot,
        render,
        coverage,
        report_hash=report_hash,
        decisions=decisions,
        inference=inference,
    )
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
            Issue("COMPILER_REVIEW_MANIFEST", "info", review_manifest.manifest_hash.value),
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
                schema_version=DRAFT_SCHEMA_VERSION,
                version=_proposal_version(proposal_id, version_number, change),
                change=change,
                checkout_binding=snapshot.checkout_binding,
                retrieval_generation=snapshot.retrieval_generation,
                snapshot_hash=snapshot.key.value,
                report_hash=report_hash,
                render_manifest=manifest,
                review_manifest=review_manifest,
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
    if envelope.version.revision_number != selected.get("version"):
        return err("IO_FAILURE")
    if version_number is not None and envelope.version.revision_number != version_number:
        return err("IO_FAILURE")
    if selected.get("digest") != envelope.version.digest.value:
        return err("IO_FAILURE")
    if selected.get("report") != envelope.report_hash.value:
        return err("IO_FAILURE")
    selected_index = versions.index(selected)
    expected_previous = versions[selected_index - 1].get("digest") if selected_index > 0 else None
    previous = envelope.previous_version_digest.value if envelope.previous_version_digest is not None else None
    if previous != expected_previous:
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
    if envelope.schema_version >= 2:
        manifest = envelope.review_manifest
        if manifest is None:
            return err("IO_FAILURE")
        try:
            if review_manifest_hash(manifest) != manifest.manifest_hash:
                return err("IO_FAILURE")
        except ValueError:
            return err("IO_FAILURE")
        if (
            manifest.report_hash != envelope.report_hash
            or manifest.snapshot_hash != envelope.snapshot_hash
            or manifest.retrieval_generation != envelope.retrieval_generation
            or manifest.checkout_binding != envelope.checkout_binding
        ):
            return err("IO_FAILURE")
        if (
            manifest.git_head != envelope.change.git_head
            or manifest.vault_revision != envelope.change.base_revision
            or manifest.policy_digest != envelope.change.policy_digest
            or manifest.report_hash != report.report_hash
        ):
            return err("IO_FAILURE")
        manifest_issues = [issue for issue in envelope.change.issues if issue.code == "COMPILER_REVIEW_MANIFEST"]
        if len(manifest_issues) != 1 or manifest_issues[0].subject_ref != manifest.manifest_hash.value:
            return err("IO_FAILURE")
        expected_render = sorted(
            (f"{output.note_id}:{output.role}", output.content_hash.value) for output in manifest.outputs
        )
        if tuple(expected_render) != envelope.render_manifest:
            return err("IO_FAILURE")
        output_hashes = {output.note_id: output.content_hash for output in manifest.outputs}
        for operation in envelope.change.operations:
            if isinstance(operation, (Create, Replace)) and operation.artifact == "note":
                note_id = operation.note_id if isinstance(operation, Create) else operation.expected_note_id
                expected_hash = output_hashes.get(note_id) if note_id is not None else None
                if expected_hash is None or expected_hash != operation.blob.content_hash:
                    return err("IO_FAILURE")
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
