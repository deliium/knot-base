"""Read-only adapters from inert producer drafts into reviewed change sets.

Nothing here writes canonical content. Compiler drafts are projected only when the
producer supplied the strict v2 review manifest; identity drafts and explicit operator
manifests are converted into typed effects with verified byte hashes.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from knot_base.application.compiler_cache import CompilerCache
from knot_base.application.compiler_draft import load_compiler_draft
from knot_base.domain.changes import (
    Archive,
    CheckoutBinding,
    Create,
    Move,
    PublishMetadata,
    Replace,
)
from knot_base.domain.compilation import LoadedDraft
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.identity import (
    BlobKey,
    CacheKey,
    ContentHash,
    NoteId,
    ProposalId,
    Revision,
    VaultRelativePath,
)
from knot_base.domain.records import BlobRef, ByteSpan
from knot_base.domain.results import Err, Result, err, ok
from knot_base.domain.reviewed_changes import (
    FileEffect,
    ReviewedChangeSet,
    ReviewedOperation,
    ReviewOpKind,
    ReviewOriginKind,
    make_operation,
)
from knot_base.ports import DerivedArtifactReader, DerivedArtifactStore

MAX_OPERATOR_MANIFEST_BYTES = 1024 * 1024
MAX_OPERATOR_ATTACHMENT_BYTES = 64 * 1024 * 1024
_MAX_EDITS = 1024


@dataclass(frozen=True, slots=True)
class ReviewBaseline:
    base_revision: Revision
    git_head: str
    policy_digest: ContentHash
    checkout: CheckoutBinding
    inventory_digest: ContentHash
    retrieval_generation: str


@dataclass(frozen=True, slots=True)
class ReviewSelectors:
    origin: ReviewOriginKind
    proposal_id: ProposalId | None = None
    version: int | None = None
    draft_set_digest: str | None = None
    manifest_bytes: bytes | None = None


@dataclass(frozen=True, slots=True)
class ReviewReaders:
    cache: CompilerCache
    identity_reader: DerivedArtifactReader
    _store: DerivedArtifactStore
    read_vault: Callable[[VaultRelativePath, int], Result[bytes]]
    read_selected: Callable[[Path, int], Result[bytes]]


@dataclass(frozen=True, slots=True)
class ReviewInput:
    change: ReviewedChangeSet
    historical: bool = False


def load_review_origin(
    selectors: ReviewSelectors,
    readers: ReviewReaders,
    baseline: ReviewBaseline,
) -> Result[ReviewInput]:
    if selectors.origin == "compiler":
        if selectors.proposal_id is None:
            return err("INVALID_ARGUMENT")
        return _compiler_input(readers.cache, selectors.proposal_id, selectors.version)
    if selectors.origin == "identity":
        if selectors.draft_set_digest is None:
            return err("INVALID_ARGUMENT")
        return _identity_input(readers, selectors.draft_set_digest, baseline)
    if selectors.origin == "operator":
        if selectors.manifest_bytes is None:
            return err("INVALID_ARGUMENT")
        return _operator_input(readers, selectors.manifest_bytes, baseline)
    return err("INVALID_ARGUMENT")  # type: ignore[unreachable]


def _compiler_input(
    cache: CompilerCache,
    proposal_id: ProposalId,
    version: int | None,
) -> Result[ReviewInput]:
    loaded = load_compiler_draft(cache, proposal_id, version)
    if isinstance(loaded, Err):
        return loaded
    return _project_compiler(loaded.value)


def _project_compiler(draft: LoadedDraft) -> Result[ReviewInput]:
    envelope = draft.envelope
    manifest = envelope.review_manifest
    if envelope.schema_version < 2 or manifest is None:
        return err("DRAFT_INCOMPLETE")
    change = envelope.change
    origin_ref = f"{envelope.version.proposal_id}@{envelope.version.revision_number}"
    operations = [
        operation
        for ordinal, item in enumerate(change.operations)
        for operation in [_project_operation(origin_ref, ordinal, item)]
        if operation is not None
    ]
    if len(operations) != len(change.operations):
        return err("DRAFT_INCOMPLETE")
    risks: list[str] = []
    if draft.report.status == "needs_review":
        risks.append("compiler coverage requires human review")
    if draft.report.status == "blocked":
        risks.append("compiler coverage is blocked")
    if draft.report.counters.omitted:
        risks.append("source elements were explicitly omitted")
    if any(not asset.verified or asset.opaque for asset in manifest.assets):
        risks.append("opaque asset bytes are verified but meaning is not")
    if manifest.inference_level != "none":
        risks.append("model suggestions were used")
    if any(issue.severity == "blocking" for issue in change.issues):
        risks.append("the producer reported blocking issues")
    projected = ReviewedChangeSet(
        schema_version=2,
        proposal_id=change.proposal_id,
        revision_number=envelope.version.revision_number,
        base_revision=change.base_revision,
        git_head=change.git_head,
        policy_digest=change.policy_digest,
        checkout=envelope.checkout_binding,
        origin_kind="compiler",
        origin_ref=f"{envelope.version.proposal_id}@{envelope.version.revision_number}",
        origin_digest=envelope.version.digest,
        retrieval_generation=envelope.retrieval_generation,
        inventory_digest=manifest.inventory_digest,
        review_manifest_hash=manifest.manifest_hash,
        operations=tuple(operations),
        evidence_mappings=change.evidence_mappings,
        assets=tuple(
            FileEffect(
                path=asset.path,
                artifact="attachment",
                note_id=None,
                content_hash=asset.content_hash,
                size=asset.size,
            )
            for asset in manifest.assets
            if asset.content_hash is not None
        ),
        issues=change.issues,
        risks=tuple(sorted(set(risks))),
    )
    return ok(ReviewInput(projected))


def _project_operation(
    origin_ref: str,
    ordinal: int,
    item: object,
) -> ReviewedOperation | None:
    if isinstance(item, Create):
        after = FileEffect(
            path=item.target,
            artifact=item.artifact,
            note_id=item.note_id,
            content_hash=item.blob.content_hash,
            size=item.blob.size,
        )
        kind: ReviewOpKind = "ATTACH" if item.artifact == "attachment" else "CREATE"
        if item.artifact == "metadata":
            kind = "PUBLISH_METADATA"
        return make_operation(
            origin_ref,
            ordinal=ordinal,
            kind=kind,
            artifact=item.artifact,
            target=item.target,
            before=None,
            after=after,
            blob=item.blob,
            note_id=item.note_id,
        )
    if isinstance(item, Replace):
        expected_note_id = item.expected_note_id or (item.id_migration.old_note_id if item.id_migration else None)
        after_note_id = item.id_migration.new_note_id if item.id_migration is not None else expected_note_id
        before = FileEffect(
            path=item.target,
            artifact=item.artifact,
            note_id=expected_note_id,
            content_hash=item.expected_hash,
        )
        after = FileEffect(
            path=item.target,
            artifact=item.artifact,
            note_id=after_note_id,
            content_hash=item.blob.content_hash,
            size=item.blob.size,
        )
        if item.artifact == "metadata":
            return make_operation(
                origin_ref,
                ordinal=ordinal,
                kind="PUBLISH_METADATA",
                artifact="metadata",
                target=item.target,
                before=before,
                after=after,
                blob=item.blob,
            )
        return make_operation(
            origin_ref,
            ordinal=ordinal,
            kind="EDIT",
            artifact=item.artifact,
            target=item.target,
            before=before,
            after=after,
            blob=item.blob,
            note_id=after_note_id,
            id_migration=item.id_migration,
        )
    if isinstance(item, (Move, Archive)):
        before = FileEffect(
            path=item.source,
            artifact=item.artifact,
            note_id=item.source_note_id,
            content_hash=item.source_hash,
        )
        after = FileEffect(
            path=item.target,
            artifact=item.artifact,
            note_id=item.source_note_id,
            content_hash=item.source_hash,
        )
        return make_operation(
            origin_ref,
            ordinal=ordinal,
            kind="MOVE" if isinstance(item, Move) else "ARCHIVE",
            artifact=item.artifact,
            target=item.target,
            before=before,
            after=after,
            note_id=item.source_note_id,
            source_path=item.source,
        )
    if isinstance(item, PublishMetadata):
        after = FileEffect(
            path=item.target,
            artifact="metadata",
            note_id=None,
            content_hash=item.blob.content_hash,
            size=item.blob.size,
        )
        return make_operation(
            origin_ref,
            ordinal=ordinal,
            kind="PUBLISH_METADATA",
            artifact="metadata",
            target=item.target,
            before=None,
            after=after,
            blob=item.blob,
        )
    return None


def _identity_input(readers: ReviewReaders, digest: str, baseline: ReviewBaseline) -> Result[ReviewInput]:
    if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
        return err("INVALID_ARGUMENT")
    payload = readers.identity_reader.read_json(
        CacheKey(f"drafts/identities/{digest}/set"),
        MAX_OPERATOR_MANIFEST_BYTES,
    )
    if isinstance(payload, Err):
        return payload
    if payload.value is None:
        return err("NOT_FOUND")
    try:
        draft_set = _identity_payload(payload.value, digest)
    except ValueError:
        return err("IDENTITY_CONFLICT")
    if draft_set.inventory_digest != digest:
        return err("IDENTITY_CONFLICT")
    if draft_set.base_git_head is None or draft_set.base_git_head != baseline.git_head:
        return err("STALE_REVISION")
    operations: list[ReviewedOperation] = []
    for ordinal, draft in enumerate(draft_set.drafts):
        read = readers.read_vault(draft.path, MAX_OPERATOR_ATTACHMENT_BYTES)
        if isinstance(read, Err):
            return read
        raw = read.value
        if ContentHash.of_bytes(raw) != draft.base_note_hash:
            return err("STALE_REVISION")
        spliced = _splice_identity(
            raw,
            draft.operation,
            draft.current_id_raw,
            draft.proposed_note_id,
            draft.insertion_offset,
        )
        if spliced is None:
            return err("IDENTITY_CONFLICT")
        written = _write_blob(readers, spliced)
        if isinstance(written, Err):
            return written
        postimage, blob = written.value
        before = FileEffect(
            path=draft.path,
            artifact="note",
            note_id=None,
            content_hash=ContentHash.of_bytes(raw),
            size=len(raw),
            raw_id=draft.current_id_raw if draft.current_id_raw is not None else "",
        )
        after = FileEffect(
            path=draft.path,
            artifact="note",
            note_id=draft.proposed_note_id,
            content_hash=ContentHash.of_bytes(postimage),
            size=len(postimage),
        )
        operations.append(
            make_operation(
                digest,
                ordinal=ordinal,
                kind="EDIT",
                artifact="note",
                target=draft.path,
                before=before,
                after=after,
                blob=blob,
                note_id=draft.proposed_note_id,
            )
        )
    if not operations:
        return err("DRAFT_INCOMPLETE")
    projected = ReviewedChangeSet(
        schema_version=2,
        proposal_id=ProposalId(f"identity-{digest[:32]}"),
        revision_number=1,
        base_revision=baseline.base_revision,
        git_head=baseline.git_head,
        policy_digest=baseline.policy_digest,
        checkout=baseline.checkout,
        origin_kind="identity",
        origin_ref=digest,
        origin_digest=ContentHash(digest),
        retrieval_generation=baseline.retrieval_generation,
        inventory_digest=ContentHash(digest),
        review_manifest_hash=None,
        operations=tuple(operations),
        risks=("identity migration changes canonical UUID values",),
    )
    return ok(ReviewInput(projected))


@dataclass(frozen=True, slots=True)
class _IdentityDraft:
    path: VaultRelativePath
    operation: str
    current_id_raw: str | None
    proposed_note_id: NoteId
    base_note_hash: ContentHash
    insertion_offset: int


@dataclass(frozen=True, slots=True)
class _IdentityDraftSet:
    inventory_digest: str
    base_git_head: str | None
    drafts: tuple[_IdentityDraft, ...]


def _identity_payload(payload: dict[str, object], digest: str) -> _IdentityDraftSet:
    if payload.get("schema_version") != 1 or payload.get("no_apply") is not True:
        raise ValueError("unsupported identity draft set")
    if payload.get("inventory_digest") != digest:
        raise ValueError("identity digest mismatch")
    raw_git_head = payload.get("base_git_head")
    if raw_git_head is not None and (not isinstance(raw_git_head, str) or len(raw_git_head) not in {40, 64}):
        raise ValueError("malformed identity baseline")
    raw_drafts = payload.get("drafts")
    if not isinstance(raw_drafts, list):
        raise ValueError("malformed identity drafts")
    drafts: list[_IdentityDraft] = []
    for item in raw_drafts:
        if not isinstance(item, dict):
            raise ValueError("malformed identity draft")
        operation = item.get("operation")
        if operation not in {"add_id", "replace_id"}:
            raise ValueError("unknown identity operation")
        raw_current = item.get("current_id_raw")
        drafts.append(
            _IdentityDraft(
                path=VaultRelativePath(str(item["path"])),
                operation=str(operation),
                current_id_raw=str(raw_current) if raw_current is not None else None,
                proposed_note_id=NoteId(str(item["proposed_note_id"])),
                base_note_hash=ContentHash(str(item["base_note_hash"])),
                insertion_offset=int(item.get("insertion_offset", 0)),
            )
        )
    return _IdentityDraftSet(
        inventory_digest=digest,
        base_git_head=raw_git_head,
        drafts=tuple(drafts),
    )


def _splice_identity(
    raw: bytes,
    operation: str,
    current_id_raw: str | None,
    proposed: NoteId,
    insertion_offset: int,
) -> bytes | None:
    parsed = parse_frontmatter(raw)
    if operation == "replace_id":
        entry = next((item for item in parsed.frontmatter.entries if item.key == "id"), None)
        if entry is None or entry.value_span is None:
            return None
        span = entry.value_span
        if not (0 <= span.start_byte <= span.end_byte <= len(raw)):
            return None
        try:
            candidate = raw[: span.start_byte] + str(proposed).encode("ascii") + raw[span.end_byte :]
        except (IndexError, UnicodeEncodeError):
            return None
    else:
        newline = b"\r\n" if b"\r\n" in raw[: max(insertion_offset, 0) + 4] else b"\n"
        offset = insertion_offset
        if offset < 0 or offset > len(raw):
            return None
        if parsed.frontmatter.status == "absent":
            prefix = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
            body = raw[len(prefix) :]
            header = b"---" + newline + b"id: " + str(proposed).encode("ascii") + newline + b"---" + newline
            candidate = prefix + header + body
        else:
            insertion = b"id: " + str(proposed).encode("ascii") + newline
            if offset > 0 and raw[offset - 1 : offset] not in {b"\n", b"\r"}:
                insertion = newline + insertion
            candidate = raw[:offset] + insertion + raw[offset:]
    reparsed = parse_frontmatter(candidate).frontmatter
    if reparsed.id_value != str(proposed):
        return None
    return candidate


def _operator_input(readers: ReviewReaders, raw_manifest: bytes, baseline: ReviewBaseline) -> Result[ReviewInput]:
    if len(raw_manifest) > MAX_OPERATOR_MANIFEST_BYTES:
        return err("INVALID_ARGUMENT")
    try:
        payload = json.loads(raw_manifest.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return err("INVALID_ARGUMENT")
    if not isinstance(payload, dict):
        return err("INVALID_ARGUMENT")
    required = {"schema_version", "base_revision", "git_head", "policy_digest", "inventory_digest", "operations"}
    if set(payload) != required or payload["schema_version"] != 1:
        return err("INVALID_ARGUMENT")
    if (
        payload["base_revision"] != baseline.base_revision
        or payload["git_head"] != baseline.git_head
        or payload["policy_digest"] != baseline.policy_digest.value
        or payload["inventory_digest"] != baseline.inventory_digest.value
    ):
        return err("STALE_REVISION")
    raw_operations = payload["operations"]
    if not isinstance(raw_operations, list) or not raw_operations:
        return err("INVALID_ARGUMENT")
    operations: list[ReviewedOperation] = []
    risks: list[str] = []
    digest = ContentHash.of_bytes(raw_manifest)
    origin_ref = f"operator:{digest.value}"
    for ordinal, item in enumerate(raw_operations):
        if not isinstance(item, dict):
            return err("INVALID_ARGUMENT")
        operation = _operator_operation(readers, origin_ref, ordinal, item)
        if isinstance(operation, Err):
            return operation
        operations.append(operation.value)
        if operation.value.destructive:
            risks.append("explicit destructive removal requires a retained original")
    projected = ReviewedChangeSet(
        schema_version=2,
        proposal_id=ProposalId(f"operator-{digest.value[:32]}"),
        revision_number=1,
        base_revision=baseline.base_revision,
        git_head=baseline.git_head,
        policy_digest=baseline.policy_digest,
        checkout=baseline.checkout,
        origin_kind="operator",
        origin_ref=origin_ref,
        origin_digest=digest,
        retrieval_generation=baseline.retrieval_generation,
        inventory_digest=baseline.inventory_digest,
        review_manifest_hash=None,
        operations=tuple(operations),
        risks=tuple(sorted(set(risks))),
    )
    return ok(ReviewInput(projected))


def _operator_operation(
    readers: ReviewReaders,
    origin_ref: str,
    ordinal: int,
    item: dict[str, object],
) -> Result[ReviewedOperation]:
    kind = item.get("kind")
    if kind == "ATTACH":
        return _operator_attach(readers, origin_ref, ordinal, item)
    if kind in {"MOVE", "ARCHIVE"}:
        return _operator_relocate(readers, origin_ref, ordinal, item, kind)
    if kind == "DELETE":
        return _operator_delete(readers, origin_ref, ordinal, item)
    if kind == "RELINK":
        return _operator_relink(readers, origin_ref, ordinal, item)
    if kind == "PUBLISH_METADATA":
        return _operator_metadata(readers, origin_ref, ordinal, item)
    return err("INVALID_ARGUMENT")


def _write_blob(readers: ReviewReaders, content: bytes) -> Result[tuple[bytes, BlobRef]]:
    digest = ContentHash.of_bytes(content)
    key = CacheKey(f"review/blob/{digest.value}")
    written = readers._store.write_bytes(key, content)
    if isinstance(written, Err):
        return written
    return ok((content, BlobRef(BlobKey(str(key)), digest, len(content))))


def _operator_attach(
    readers: ReviewReaders, origin_ref: str, ordinal: int, item: dict[str, object]
) -> Result[ReviewedOperation]:
    if set(item) != {"kind", "target", "input"}:
        return err("INVALID_ARGUMENT")
    target = _safe_path(item.get("target"))
    input_path = item.get("input")
    if target is None or not isinstance(input_path, str) or not Path(input_path).is_absolute():
        return err("UNSAFE_PATH")
    read = readers.read_selected(Path(input_path), MAX_OPERATOR_ATTACHMENT_BYTES)
    if isinstance(read, Err):
        return read
    stored = _write_blob(readers, read.value)
    if isinstance(stored, Err):
        return stored
    content, blob = stored.value
    after = FileEffect(target, "attachment", None, blob.content_hash, len(content))
    return ok(
        make_operation(
            origin_ref,
            ordinal=ordinal,
            kind="ATTACH",
            artifact="attachment",
            target=target,
            before=None,
            after=after,
            blob=blob,
        )
    )


def _operator_relocate(
    readers: ReviewReaders,
    origin_ref: str,
    ordinal: int,
    item: dict[str, object],
    kind: Literal["MOVE", "ARCHIVE"],
) -> Result[ReviewedOperation]:
    if set(item) != {"kind", "source", "target"}:
        return err("INVALID_ARGUMENT")
    source = _safe_path(item.get("source"))
    target = _safe_path(item.get("target"))
    if source is None or target is None:
        return err("UNSAFE_PATH")
    read = readers.read_vault(source, MAX_OPERATOR_ATTACHMENT_BYTES)
    if isinstance(read, Err):
        return read
    note_id, raw_id = _note_identity(source, read.value)
    if source.value.endswith(".md") and note_id is None:
        return err("IDENTITY_CONFLICT")
    before = FileEffect(
        path=source,
        artifact="note" if source.value.endswith(".md") else "attachment",
        note_id=note_id,
        raw_id=raw_id,
        content_hash=ContentHash.of_bytes(read.value),
        size=len(read.value),
    )
    after = FileEffect(
        path=target,
        artifact=before.artifact,
        note_id=note_id,
        raw_id=raw_id,
        content_hash=before.content_hash,
        size=before.size,
    )
    return ok(
        make_operation(
            origin_ref,
            ordinal=ordinal,
            kind=kind,
            artifact=before.artifact,
            target=target,
            before=before,
            after=after,
            note_id=note_id,
            source_path=source,
        )
    )


def _operator_delete(
    readers: ReviewReaders, origin_ref: str, ordinal: int, item: dict[str, object]
) -> Result[ReviewedOperation]:
    if set(item) != {"kind", "target"}:
        return err("INVALID_ARGUMENT")
    target = _safe_path(item.get("target"))
    if target is None:
        return err("UNSAFE_PATH")
    read = readers.read_vault(target, MAX_OPERATOR_ATTACHMENT_BYTES)
    if isinstance(read, Err):
        return read
    note_id, raw_id = _note_identity(target, read.value)
    if target.value.endswith(".md") and note_id is None:
        return err("IDENTITY_CONFLICT")
    before = FileEffect(
        path=target,
        artifact="note" if target.value.endswith(".md") else "attachment",
        note_id=note_id,
        raw_id=raw_id,
        content_hash=ContentHash.of_bytes(read.value),
        size=len(read.value),
    )
    return ok(
        make_operation(
            origin_ref,
            ordinal=ordinal,
            kind="DELETE",
            artifact=before.artifact,
            target=target,
            before=before,
            after=None,
            note_id=note_id,
            destructive=True,
        )
    )


def _operator_relink(
    readers: ReviewReaders, origin_ref: str, ordinal: int, item: dict[str, object]
) -> Result[ReviewedOperation]:
    if set(item) != {"kind", "target", "edits"}:
        return err("INVALID_ARGUMENT")
    target = _safe_path(item.get("target"))
    raw_edits = item.get("edits")
    if target is None or not isinstance(raw_edits, list) or not raw_edits or len(raw_edits) > _MAX_EDITS:
        return err("INVALID_ARGUMENT")
    read = readers.read_vault(target, MAX_OPERATOR_ATTACHMENT_BYTES)
    if isinstance(read, Err):
        return read
    raw = read.value
    edits: list[tuple[int, int, bytes]] = []
    for edit in raw_edits:
        if (
            not isinstance(edit, list)
            or len(edit) != 3
            or type(edit[0]) is not int
            or type(edit[1]) is not int
            or not isinstance(edit[2], str)
        ):
            return err("INVALID_ARGUMENT")
        start, end, text = edit
        if not (0 <= start < end <= len(raw)):
            return err("INVALID_ARGUMENT")
        edits.append((start, end, text.encode("utf-8")))
    combined = bytearray()
    cursor = 0
    for start, end, replacement in sorted(edits):
        if start < cursor:
            return err("INVALID_ARGUMENT")
        combined.extend(raw[cursor:start])
        combined.extend(replacement)
        cursor = end
    combined.extend(raw[cursor:])
    postimage = bytes(combined)
    stored = _write_blob(readers, postimage)
    if isinstance(stored, Err):
        return stored
    postimage, blob = stored.value
    note_id, raw_id = _note_identity(target, raw)
    if note_id is None:
        return err("IDENTITY_CONFLICT")
    before = FileEffect(target, "note", note_id, ContentHash.of_bytes(raw), len(raw), raw_id=raw_id)
    after = FileEffect(target, "note", note_id, blob.content_hash, len(postimage), raw_id=raw_id)
    return ok(
        make_operation(
            origin_ref,
            ordinal=ordinal,
            kind="RELINK",
            artifact="note",
            target=target,
            before=before,
            after=after,
            blob=blob,
            note_id=note_id,
            link_spans=tuple(ByteSpan(start, end) for start, end, _text in edits),
        )
    )


def _operator_metadata(
    readers: ReviewReaders, origin_ref: str, ordinal: int, item: dict[str, object]
) -> Result[ReviewedOperation]:
    if set(item) != {"kind", "target", "content_base64"}:
        return err("INVALID_ARGUMENT")
    target = _safe_path(item.get("target"))
    encoded = item.get("content_base64")
    if target is None or not target.value.startswith(".knowledge/") or not isinstance(encoded, str):
        return err("INVALID_ARGUMENT")
    try:
        content = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return err("INVALID_ARGUMENT")
    if len(content) > MAX_OPERATOR_ATTACHMENT_BYTES:
        return err("INVALID_ARGUMENT")
    stored = _write_blob(readers, content)
    if isinstance(stored, Err):
        return stored
    content, blob = stored.value
    after = FileEffect(target, "metadata", None, blob.content_hash, len(content))
    return ok(
        make_operation(
            origin_ref,
            ordinal=ordinal,
            kind="PUBLISH_METADATA",
            artifact="metadata",
            target=target,
            before=None,
            after=after,
            blob=blob,
        )
    )


def _note_identity(path: VaultRelativePath, raw: bytes) -> tuple[NoteId | None, str | None]:
    if not path.value.endswith(".md"):
        return None, None
    parsed = parse_frontmatter(raw).frontmatter
    if parsed.id_value is None:
        return None, None
    try:
        return NoteId.parse(parsed.id_value), None
    except ValueError:
        return None, parsed.id_value


def _safe_path(value: object) -> VaultRelativePath | None:
    if not isinstance(value, str):
        return None
    try:
        return VaultRelativePath(value)
    except ValueError:
        return None


__all__ = [
    "ReviewBaseline",
    "ReviewInput",
    "ReviewReaders",
    "ReviewSelectors",
    "load_review_origin",
]
