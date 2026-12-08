"""Review lifecycle and human-authority transitions.

Persistent state records intent only. A fresh, in-process confirmation is still required
immediately before preparation; persistent approval alone never authorizes a write.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace

from knot_base.application.proposal_review import ReviewProjection
from knot_base.domain.changes import ApplyRequest, ArtifactKind, ProposalVersion
from knot_base.domain.identity import ContentHash, ProposalId
from knot_base.domain.results import Err, Result, err, ok
from knot_base.domain.reviewed_changes import ReviewedChangeSet, review_digest
from knot_base.domain.reviews import ReviewConfirmation, ReviewIntent, ReviewRecord, ReviewState
from knot_base.ports import ReviewStateStore

_REVIEW_SCHEMA_VERSION = 1
_ALLOWED = {
    "DRAFT": {"VALIDATED", "REJECTED", "STALE", "FAILED"},
    "VALIDATED": {"PENDING", "APPROVED", "REJECTED", "STALE", "FAILED"},
    "PENDING": {"APPROVED", "REJECTED", "STALE", "FAILED"},
    "APPROVED": {"APPLYING", "REJECTED", "STALE", "FAILED"},
    "APPLYING": {"APPLIED", "FAILED", "ROLLED_BACK", "STALE"},
    "FAILED": {"REJECTED", "STALE"},
    "STALE": {"REJECTED"},
    "REJECTED": set(),
    "APPLIED": set(),
    "ROLLED_BACK": set(),
}


def new_record(change: ReviewedChangeSet) -> ReviewRecord:
    return ReviewRecord(
        proposal_id=change.proposal_id,
        revision_number=change.revision_number,
        review_digest=review_digest(change),
        state="DRAFT",
        sequence=0,
    )


def transition(
    record: ReviewRecord,
    state: ReviewState,
    *,
    reason: str = "",
    acknowledgement_digest: ContentHash | None = None,
) -> Result[ReviewRecord]:
    if state not in _ALLOWED.get(record.state, set()):
        return err("APPROVAL_INVALID")
    if record.state in {"APPLIED", "REJECTED", "ROLLED_BACK"}:
        return err("APPROVAL_INVALID")
    return ok(
        replace(
            record,
            state=state,
            sequence=record.sequence + 1,
            reason=reason,
            acknowledgement_digest=acknowledgement_digest,
        )
    )


def mark_validated(change: ReviewedChangeSet, record: ReviewRecord) -> Result[ReviewRecord]:
    if review_digest(change) != record.review_digest:
        return err("STALE_REVISION")
    return transition(record, "VALIDATED")


def record_approval(
    record: ReviewRecord,
    projection: ReviewProjection,
    *,
    acknowledged: tuple[str, ...],
    reviewer: str,
    challenge: str,
) -> Result[ReviewRecord]:
    if record.state not in {"VALIDATED", "PENDING"}:
        return err("APPROVAL_REQUIRED")
    if record.review_digest != projection.review_digest:
        return err("APPROVAL_INVALID")
    if not reviewer.strip() or not challenge.strip():
        return err("APPROVAL_REQUIRED")
    missing = set(projection.acknowledgements) - set(acknowledged)
    if missing:
        return err("APPROVAL_REQUIRED")
    digest = acknowledgement_digest(projection, acknowledged)
    return transition(record, "APPROVED", acknowledgement_digest=digest)


def record_rejection(record: ReviewRecord, reason: str) -> Result[ReviewRecord]:
    if not reason.strip():
        return err("INVALID_ARGUMENT")
    return transition(record, "REJECTED", reason=reason)


def acknowledgement_digest(projection: ReviewProjection, acknowledged: tuple[str, ...]) -> ContentHash:
    payload = {
        "review": projection.review_digest.value,
        "projection": projection.projection_digest.value,
        "acknowledged": sorted(set(acknowledged)),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return ContentHash(hashlib.sha256(b"knot-base:review-ack:v1\x00" + encoded).hexdigest())


def build_apply_request(
    change: ReviewedChangeSet,
    projection: ReviewProjection,
    record: ReviewRecord,
    *,
    challenge: str,
    acknowledged: tuple[str, ...],
) -> Result[ApplyRequest]:
    if record.state != "APPROVED":
        return err("APPROVAL_REQUIRED")
    digest = review_digest(change)
    if digest != record.review_digest or projection.review_digest != digest:
        return err("APPROVAL_INVALID")
    if record.acknowledgement_digest != acknowledgement_digest(projection, acknowledged):
        return err("APPROVAL_INVALID")
    if not challenge.strip():
        return err("APPROVAL_REQUIRED")
    return ok(
        ApplyRequest(
            version=ProposalVersion(change.proposal_id, change.revision_number, digest),
            change_digest=digest,
            permission_scope=_artifact_scope(change),
            checkout=change.checkout,
            session_challenge=challenge,
            reviewed_digest=digest,
            projection_digest=projection.projection_digest,
            reviewed_scope=reviewed_scope(change),
            acknowledgements=tuple(sorted(set(acknowledged))),
        )
    )


def reviewed_scope(change: ReviewedChangeSet) -> tuple[str, ...]:
    paths: set[str] = set()
    for operation in change.operations:
        for effect in (operation.before, operation.after):
            if effect is not None:
                paths.add(effect.path.value)
    return tuple(sorted(paths))


def _artifact_scope(change: ReviewedChangeSet) -> tuple[ArtifactKind, ...]:
    order: dict[ArtifactKind, int] = {"note": 0, "attachment": 1, "original": 2, "metadata": 3}
    kinds = {operation.artifact for operation in change.operations}
    return tuple(sorted(kinds, key=lambda kind: order[kind]))


def record_to_payload(record: ReviewRecord) -> dict[str, object]:
    return {
        "schema_version": _REVIEW_SCHEMA_VERSION,
        "proposal_id": str(record.proposal_id),
        "revision_number": record.revision_number,
        "review_digest": record.review_digest.value,
        "state": record.state,
        "sequence": record.sequence,
        "acknowledgement_digest": (
            record.acknowledgement_digest.value if record.acknowledgement_digest is not None else None
        ),
        "reason": record.reason,
    }


def record_from_payload(payload: dict[str, object]) -> Result[ReviewRecord]:
    if payload.get("schema_version") != _REVIEW_SCHEMA_VERSION:
        return err("IO_FAILURE")
    try:
        ack = payload.get("acknowledgement_digest")
        return ok(
            ReviewRecord(
                proposal_id=ProposalId(str(payload["proposal_id"])),
                revision_number=int(str(payload["revision_number"])),
                review_digest=ContentHash(str(payload["review_digest"])),
                state=payload["state"],  # type: ignore[arg-type]
                sequence=int(str(payload["sequence"])),
                acknowledgement_digest=ContentHash(str(ack)) if ack is not None else None,
                reason=str(payload.get("reason", "")),
            )
        )
    except (KeyError, TypeError, ValueError):
        return err("IO_FAILURE")


def persist_transition(
    store: ReviewStateStore,
    record: ReviewRecord,
    *,
    expected_sequence: int | None,
) -> Result[ReviewRecord]:
    written = store.compare_and_swap(record.proposal_id, expected_sequence, record_to_payload(record))
    if isinstance(written, Err):
        return written
    audit = store.append_audit(
        record.proposal_id,
        {
            "sequence": record.sequence,
            "state": record.state,
            "revision_number": record.revision_number,
            "review_digest": record.review_digest.value,
            "reason": record.reason,
        },
    )
    if isinstance(audit, Err):
        return audit
    return ok(record)


def load_record(store: ReviewStateStore, proposal_id: ProposalId) -> Result[ReviewRecord | None]:
    payload = store.load(proposal_id)
    if isinstance(payload, Err):
        return payload
    if payload.value is None:
        return ok(None)
    decoded = record_from_payload(payload.value)
    if isinstance(decoded, Err):
        return decoded
    return ok(decoded.value)


__all__ = [
    "ReviewConfirmation",
    "ReviewIntent",
    "ReviewRecord",
    "ReviewState",
    "acknowledgement_digest",
    "build_apply_request",
    "load_record",
    "mark_validated",
    "new_record",
    "persist_transition",
    "record_approval",
    "record_from_payload",
    "record_rejection",
    "record_to_payload",
    "reviewed_scope",
    "transition",
]
