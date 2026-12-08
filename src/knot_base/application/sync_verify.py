"""Compose a read-only verification from independent local observations."""

from __future__ import annotations

from knot_base.domain.sync import SyncObservation, SyncVerification


def build_verification(
    observation: SyncObservation,
    *,
    index_state: str,
    pending_proposals: int,
    recovery_required: bool,
) -> SyncVerification:
    return SyncVerification(
        relation=observation.relation,
        ahead=observation.ahead,
        behind=observation.behind,
        clean=not observation.dirty,
        index_state=index_state,
        pending_proposals=max(0, pending_proposals),
        recovery_required=recovery_required,
        complete=observation.complete,
    )


__all__ = ["build_verification"]
