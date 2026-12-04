"""Application use cases. They orchestrate ports but never touch the filesystem."""

from __future__ import annotations

from knot_base.domain.changes import (
    ApplyReceipt,
    ApplyRequest,
    ProposalVersion,
    TrustedSession,
    changeset_digest,
    permission_scope,
)
from knot_base.domain.results import Err, Result, err, has_blocking
from knot_base.ports import ChangeApplier, PermitVerifier, ProposalStore


def apply_reviewed(
    version: ProposalVersion,
    *,
    proposals: ProposalStore,
    verifier: PermitVerifier,
    applier: ChangeApplier,
    session: TrustedSession,
) -> Result[ApplyReceipt]:
    loaded = proposals.load(version)
    if isinstance(loaded, Err):
        return loaded
    change = loaded.value
    if change.proposal_id != version.proposal_id or change.revision_number != version.revision_number:
        return err("APPROVAL_INVALID")
    digest = changeset_digest(change)
    if digest != version.digest:
        return err("APPROVAL_INVALID")
    if has_blocking(change.issues):
        return err("APPROVAL_INVALID")
    request = ApplyRequest(
        version=version,
        change_digest=digest,
        permission_scope=permission_scope(change),
        checkout=session.checkout,
        session_challenge=session.session_challenge,
    )
    verified = verifier.verify(request)
    if isinstance(verified, Err):
        return verified
    return applier.apply(change, verified.value)
