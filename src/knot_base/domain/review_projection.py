"""Deterministic review projection values shared by CLI, adapters and tests."""

from __future__ import annotations

from dataclasses import dataclass

from knot_base.domain.identity import ContentHash
from knot_base.domain.reviewed_changes import ReviewedOperation

REVIEW_PROJECTION_VERSION = 1
MAX_DIFF_BYTES = 1024 * 1024


@dataclass(frozen=True, slots=True)
class OperationSummary:
    ordinal: int
    op_id: str
    kind: str
    artifact: str
    target: str
    note_id: str | None
    before_hash: str | None
    after_hash: str | None
    destructive: bool

    @classmethod
    def from_operation(cls, operation: ReviewedOperation) -> OperationSummary:
        return cls(
            ordinal=operation.ordinal,
            op_id=operation.op_id.value if operation.op_id is not None else "",
            kind=operation.kind,
            artifact=operation.artifact,
            target=operation.target.value,
            note_id=str(operation.note_id) if operation.note_id is not None else None,
            before_hash=operation.before.content_hash.value if operation.before is not None else None,
            after_hash=operation.after.content_hash.value if operation.after is not None else None,
            destructive=operation.destructive,
        )


@dataclass(frozen=True, slots=True)
class ReviewProjection:
    schema_version: int
    proposal_id: str
    revision_number: int
    review_digest: ContentHash
    origin_kind: str
    origin_ref: str
    scope: tuple[str, ...]
    operations: tuple[OperationSummary, ...]
    new_notes: tuple[str, ...]
    changed_notes: tuple[str, ...]
    assets: tuple[tuple[str, str], ...]
    acknowledgements: tuple[str, ...]
    risks: tuple[str, ...]
    checks: tuple[str, ...]
    diff: str
    projection_digest: ContentHash


__all__ = [
    "MAX_DIFF_BYTES",
    "REVIEW_PROJECTION_VERSION",
    "OperationSummary",
    "ReviewProjection",
]
