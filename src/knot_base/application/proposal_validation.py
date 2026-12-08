"""Validate a reviewed change against one coherent live vault observation.

Validation is read-only. It rechecks every bound hash/UUID, destination, identity,
attachment, evidence span and destructive pre-condition and returns the exact scope
that approval must name.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from knot_base.domain.changes import CheckoutBinding
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.identity import ContentHash, NoteId, Revision, VaultRelativePath
from knot_base.domain.records import BlobRef, ByteSpan, SectionLabel
from knot_base.domain.results import Err, Ok, Result, err, has_blocking, ok
from knot_base.domain.reviewed_changes import (
    FileEffect,
    ReviewedChangeSet,
    ReviewedOperation,
    required_acknowledgements,
    review_digest,
    review_scope,
)

MAX_VALIDATED_BYTES = 256 * 1024 * 1024
Existence = Literal["file", "missing", "unsafe"]


@dataclass(frozen=True, slots=True)
class LiveVaultSession:
    checkout: CheckoutBinding
    git_head: str
    base_revision: Revision
    policy_digest: ContentHash
    inventory_digest: ContentHash
    retrieval_generation: str
    read: Callable[[VaultRelativePath, int], Result[bytes]]
    read_blob: Callable[[BlobRef], Result[bytes]]
    note_ids: tuple[tuple[VaultRelativePath, NoteId], ...] = ()
    status: Callable[[VaultRelativePath], Result[Existence]] | None = None

    def note_id_for(self, path: VaultRelativePath) -> NoteId | None:
        return next((note_id for candidate, note_id in self.note_ids if candidate == path), None)


@dataclass(frozen=True, slots=True)
class ValidatedReview:
    change: ReviewedChangeSet
    digest: ContentHash
    scope: tuple[str, ...]
    acknowledgements: tuple[str, ...]
    warnings: tuple[str, ...]
    checks: tuple[str, ...]
    postimages: tuple[tuple[str, bytes], ...]
    preimages: tuple[tuple[str, bytes], ...] = ()


def validate_proposal(change: ReviewedChangeSet, session: LiveVaultSession) -> Result[ValidatedReview]:
    if change.checkout != session.checkout:
        return err("STALE_REVISION")
    if change.git_head != session.git_head:
        return err("STALE_REVISION")
    if (
        change.base_revision != session.base_revision
        or change.policy_digest != session.policy_digest
        or change.inventory_digest != session.inventory_digest
    ):
        return err("STALE_REVISION")
    if change.retrieval_generation != session.retrieval_generation:
        return err("STALE_REVISION")
    if has_blocking(change.issues):
        return err("APPROVAL_INVALID")

    postimages: dict[str, bytes] = {}
    preimages: dict[str, bytes] = {}
    total = 0
    acknowledgements = set(required_acknowledgements(change))
    checks: list[str] = ["bindings"]
    for operation in change.operations:
        result = _validate_operation(change, operation, session, postimages, preimages)
        if isinstance(result, Err):
            return result
        total += result.value
        if total > MAX_VALIDATED_BYTES:
            return err("REVIEW_LIMIT")
        if operation.kind in {"CREATE", "ATTACH", "EDIT", "RELINK", "MOVE", "ARCHIVE"} and operation.artifact == "note":
            checks.append(f"uuid:{operation.ordinal}")
    for asset in change.assets:
        checked = _verify_effect(asset, session)
        if isinstance(checked, Err):
            return checked
        total += len(checked.value)
    duplicate = _duplicate_identity(change, session)
    if duplicate is not None:
        return err("IDENTITY_CONFLICT")
    _collect_omissions(change, acknowledgements)
    if change.origin_kind == "compiler":
        coverage = _validate_coverage(change, postimages)
        if isinstance(coverage, Err):
            return coverage
        checks.append("coverage")
    return ok(
        ValidatedReview(
            change=change,
            digest=review_digest(change),
            scope=review_scope(change),
            acknowledgements=tuple(sorted(acknowledgements)),
            warnings=change.risks,
            checks=tuple(checks),
            postimages=tuple(sorted(postimages.items())),
            preimages=tuple(sorted(preimages.items())),
        )
    )


def _validate_operation(
    change: ReviewedChangeSet,
    operation: ReviewedOperation,
    session: LiveVaultSession,
    postimages: dict[str, bytes],
    preimages: dict[str, bytes],
) -> Result[int]:
    del change
    consumed = 0
    if operation.before is not None:
        before = _verify_effect(operation.before, session)
        if isinstance(before, Err):
            return before
        consumed += len(before.value)
        preimages[str(operation.ordinal)] = before.value
        if (
            operation.before.artifact == "note"
            and operation.before.note_id is not None
            and _note_identity(before.value) != operation.before.note_id
        ):
            return err("IDENTITY_CONFLICT")
        if operation.kind in {"MOVE", "ARCHIVE"} and operation.after is not None:
            postimages[str(operation.ordinal)] = before.value
    elif operation.kind in {"EDIT", "RELINK", "MOVE", "ARCHIVE", "DELETE"}:
        return err("STALE_REVISION")

    if operation.blob is not None:
        blob = session.read_blob(operation.blob)
        if isinstance(blob, Err):
            return blob
        if ContentHash.of_bytes(blob.value) != operation.blob.content_hash:
            return err("IO_FAILURE")
        consumed += len(blob.value)
        if operation.after is not None:
            if ContentHash.of_bytes(blob.value) != operation.after.content_hash:
                return err("IO_FAILURE")
            if operation.after.size is not None and operation.after.size != len(blob.value):
                return err("IO_FAILURE")
        postimages[str(operation.ordinal)] = blob.value
        if operation.after is not None and operation.after.artifact == "note":
            if b"<<<<<<<" in blob.value or b">>>>>>>" in blob.value:
                return err("POLICY_DENIED")
            parsed = parse_frontmatter(blob.value)
            if parsed.frontmatter.status in {"unparseable", "too_large"}:
                return err("POLICY_DENIED")
            if operation.after.note_id is not None and parsed.frontmatter.id_value != str(operation.after.note_id):
                return err("IDENTITY_CONFLICT")
    if operation.kind in {"CREATE", "ATTACH", "PUBLISH_METADATA", "MOVE", "ARCHIVE"}:
        assert operation.after is not None
        existence = _existence(operation.after.path, session)
        if isinstance(existence, Err):
            return existence
        if operation.kind == "PUBLISH_METADATA" and operation.before is not None:
            if existence.value != "file":
                return err("STALE_REVISION")
        elif existence.value != "missing":
            return err("DESTINATION_CONFLICT")
    if operation.kind == "DELETE":
        return _validate_delete(operation, session, consumed)
    if (
        operation.source_path is not None
        and operation.before is not None
        and operation.source_path != operation.before.path
    ):
        return err("UNSAFE_PATH")
    return ok(consumed)


def _verify_effect(effect: FileEffect, session: LiveVaultSession) -> Result[bytes]:
    read = session.read(effect.path, MAX_VALIDATED_BYTES)
    if isinstance(read, Err):
        if read.error.code == "NOT_FOUND":
            return err("STALE_REVISION")
        return read
    if ContentHash.of_bytes(read.value) != effect.content_hash:
        return err("STALE_REVISION")
    if effect.size is not None and effect.size != len(read.value):
        return err("STALE_REVISION")
    return ok(read.value)


def _existence(path: VaultRelativePath, session: LiveVaultSession) -> Result[Existence]:
    if session.status is not None:
        return session.status(path)
    read = session.read(path, MAX_VALIDATED_BYTES)
    if isinstance(read, Err):
        if read.error.code == "NOT_FOUND":
            return ok("missing")
        if read.error.code == "UNSAFE_PATH":
            return ok("unsafe")
        return read
    return ok("file")


def _validate_delete(operation: ReviewedOperation, session: LiveVaultSession, consumed: int) -> Result[int]:
    assert operation.before is not None
    assert operation.after is None
    retained = VaultRelativePath(f".knowledge/originals/sha256/{operation.before.content_hash.value}")
    existence = _existence(retained, session)
    if isinstance(existence, Ok) and existence.value == "file":
        check = session.read(retained, MAX_VALIDATED_BYTES)
        if isinstance(check, Ok) and ContentHash.of_bytes(check.value) == operation.before.content_hash:
            return ok(consumed)
    return err("POLICY_DENIED")


def _note_identity(raw: bytes) -> NoteId | None:
    parsed = parse_frontmatter(raw).frontmatter
    if parsed.id_value is None:
        return None
    try:
        return NoteId.parse(parsed.id_value)
    except ValueError:
        return None


def _duplicate_identity(change: ReviewedChangeSet, session: LiveVaultSession) -> NoteId | None:
    seen: dict[NoteId, VaultRelativePath] = {note_id: path for path, note_id in session.note_ids}
    moved_paths = {
        operation.before.path
        for operation in change.operations
        if operation.kind in {"MOVE", "ARCHIVE", "DELETE"} and operation.before is not None
    }
    for note_id, path in tuple(seen.items()):
        if path in moved_paths:
            del seen[note_id]
    for operation in change.operations:
        if operation.after is None or operation.after.artifact != "note" or operation.after.note_id is None:
            continue
        existing = seen.get(operation.after.note_id)
        if existing is not None and existing != operation.after.path:
            return operation.after.note_id
        seen[operation.after.note_id] = operation.after.path
    return None


def _collect_omissions(change: ReviewedChangeSet, acknowledgements: set[str]) -> None:
    for mapping in change.evidence_mappings:
        if mapping.disposition == "omitted":
            locator = mapping.evidence.locator
            if isinstance(locator, ByteSpan):
                acknowledgements.add(f"omission:{mapping.evidence.source_id}:{locator.start}-{locator.end}")


def _validate_coverage(change: ReviewedChangeSet, postimages: dict[str, bytes]) -> Result[None]:
    if not change.evidence_mappings:
        return err("COVERAGE_BLOCKED")
    for mapping in change.evidence_mappings:
        if mapping.disposition == "omitted":
            continue
        if mapping.output_path is None:
            return err("COVERAGE_BLOCKED")
        if str(mapping.output_path.value) not in review_scope(change):
            return err("COVERAGE_BLOCKED")
        locator = mapping.output_locator
        if isinstance(locator, ByteSpan):
            for operation in change.operations:
                if operation.after is not None and operation.after.path == mapping.output_path:
                    postimage = postimages.get(str(operation.ordinal))
                    if postimage is None or locator.end > len(postimage):
                        return err("COVERAGE_BLOCKED")
        elif isinstance(locator, SectionLabel) and not locator.label.strip():
            return err("COVERAGE_BLOCKED")
        else:
            return err("COVERAGE_BLOCKED")
    return ok(None)


__all__ = ["Existence", "LiveVaultSession", "ValidatedReview", "validate_proposal"]
