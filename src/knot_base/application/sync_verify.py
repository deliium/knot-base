"""Compose a read-only verification from independent local observations."""

from __future__ import annotations

from knot_base.domain.sync import SyncObservation, SyncVerification


def build_verification(
    observation: SyncObservation,
    *,
    index_state: str,
    pending_proposals: int,
    recovery_required: bool,
    uuid_issue_count: int | None,
    reference_issue_count: int | None,
    issues_complete: bool,
) -> SyncVerification:
    return SyncVerification(
        relation=observation.relation,
        ahead=observation.ahead,
        behind=observation.behind,
        clean=not observation.dirty,
        index_state=index_state,
        pending_proposals=max(0, pending_proposals),
        recovery_required=recovery_required,
        complete=observation.complete and issues_complete,
        uuid_issue_count=uuid_issue_count,
        reference_issue_count=reference_issue_count,
    )


__all__ = ["build_verification"]
