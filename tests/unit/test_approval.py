from __future__ import annotations

from pathlib import Path

from knot_base.application.workflow import apply_reviewed
from knot_base.domain.changes import (
    ApplyPermit,
    ApplyRequest,
    CheckoutBinding,
    ProposalVersion,
    ReviewDecision,
    TrustedSession,
    changeset_digest,
    permission_scope,
)
from knot_base.domain.identity import ContentHash, ProposalId, Revision, VaultFingerprint
from knot_base.domain.results import Err, Issue, Ok
from tests.fakes import (
    FakeChangeApplier,
    FakePermitVerifier,
    FakeProposalStore,
    FakeReviewGateway,
)
from tests.unit.test_changes import make_change

CHECKOUT = CheckoutBinding(VaultFingerprint.for_root(Path("/tmp/vault")), 41, 42)
SESSION = TrustedSession(CHECKOUT, "session-challenge")


def setup(*, decision: bool = True, **overrides: object):  # type: ignore[no-untyped-def]
    change = make_change(**overrides)
    store = FakeProposalStore()
    version_result = store.save_draft(change)
    assert isinstance(version_result, Ok)
    version: ProposalVersion = version_result.value
    gateway = FakeReviewGateway()
    verifier = FakePermitVerifier(gateway)
    applier = FakeChangeApplier(
        checkout=CHECKOUT,
        verifier=verifier,
        blob_contents={"blob-1": b"new body"},
    )
    if decision:
        gateway.record(
            ReviewDecision(
                approved=True,
                version=version,
                change_digest=version.digest,
                permission_scope=permission_scope(change),
                checkout=CHECKOUT,
                session_challenge="session-challenge",
                reviewer="operator",
            )
        )
    return change, version, store, gateway, verifier, applier


def test_missing_decision_requires_approval() -> None:
    change, version, store, _, verifier, applier = setup(decision=False)
    result = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=SESSION)
    assert isinstance(result, Err)
    assert result.error.code == "APPROVAL_REQUIRED"
    assert applier.state == {}


def test_rejected_decision_cannot_apply() -> None:
    change, version, store, gateway, verifier, applier = setup()
    gateway.record(
        ReviewDecision(
            approved=False,
            version=version,
            change_digest=version.digest,
            permission_scope=permission_scope(change),
            checkout=CHECKOUT,
            session_challenge="session-challenge",
            reviewer="operator",
        )
    )
    result = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=SESSION)
    assert isinstance(result, Err)
    assert result.error.code == "APPROVAL_INVALID"
    assert applier.state == {}


def test_modified_digest_scope_or_session_is_invalid() -> None:
    change = make_change()
    store = FakeProposalStore()
    version_result = store.save_draft(change)
    assert isinstance(version_result, Ok)
    version = version_result.value
    for decision in (
        ReviewDecision(
            approved=True,
            version=version,
            change_digest=ContentHash.of_bytes(b"other"),
            permission_scope=permission_scope(change),
            checkout=CHECKOUT,
            session_challenge="session-challenge",
            reviewer="operator",
        ),
        ReviewDecision(
            approved=True,
            version=version,
            change_digest=version.digest,
            permission_scope=("note", "metadata"),
            checkout=CHECKOUT,
            session_challenge="session-challenge",
            reviewer="operator",
        ),
    ):
        gateway = FakeReviewGateway()
        gateway.record(decision)
        verifier = FakePermitVerifier(gateway)
        applier = FakeChangeApplier(CHECKOUT, verifier, {"blob-1": b"new body"})
        result = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=SESSION)
        assert isinstance(result, Err)
        assert result.error.code == "APPROVAL_INVALID"

    gateway = FakeReviewGateway()
    gateway.record(
        ReviewDecision(
            approved=True,
            version=version,
            change_digest=version.digest,
            permission_scope=permission_scope(change),
            checkout=CHECKOUT,
            session_challenge="session-challenge",
            reviewer="operator",
        )
    )
    verifier = FakePermitVerifier(gateway)
    applier = FakeChangeApplier(CHECKOUT, verifier, {"blob-1": b"new body"})
    other_session = TrustedSession(CHECKOUT, "different-session")
    result = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=other_session)
    assert isinstance(result, Err)
    assert result.error.code == "APPROVAL_INVALID"


def test_substituted_root_with_same_fingerprint_is_invalid() -> None:
    change = make_change()
    store = FakeProposalStore()
    version_result = store.save_draft(change)
    assert isinstance(version_result, Ok)
    version = version_result.value
    gateway = FakeReviewGateway()
    gateway.record(
        ReviewDecision(
            approved=True,
            version=version,
            change_digest=version.digest,
            permission_scope=permission_scope(change),
            checkout=CHECKOUT,
            session_challenge="session-challenge",
            reviewer="operator",
        )
    )
    verifier = FakePermitVerifier(gateway)
    substituted = CheckoutBinding(
        CHECKOUT.fingerprint,
        CHECKOUT.device,
        CHECKOUT.inode + 1,
    )
    applier = FakeChangeApplier(substituted, verifier, {"blob-1": b"new body"})
    result = apply_reviewed(
        version,
        proposals=store,
        verifier=verifier,
        applier=applier,
        session=TrustedSession(substituted, "session-challenge"),
    )
    assert isinstance(result, Err)
    assert result.error.code == "APPROVAL_INVALID"
    assert applier.state == {}


def test_valid_approval_mutates_once_and_cannot_be_replayed() -> None:
    change, version, store, _, verifier, applier = setup()
    result = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=SESSION)
    assert isinstance(result, Ok)
    assert result.value.status == "applied"
    assert applier.state == {"Out.md": b"new body"}

    replay = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=SESSION)
    assert isinstance(replay, Err)
    assert replay.error.code == "APPROVAL_INVALID"
    assert applier.state == {"Out.md": b"new body"}


def test_already_applied_is_lookup_only_while_state_matches() -> None:
    change, version, store, _, verifier, applier = setup()
    request = ApplyRequest(
        version=version,
        change_digest=version.digest,
        permission_scope=permission_scope(change),
        checkout=CHECKOUT,
        session_challenge="session-challenge",
    )
    permit_result = verifier.verify(request)
    assert isinstance(permit_result, Ok)
    permit = permit_result.value
    first = applier.apply(change, permit)
    assert isinstance(first, Ok)
    assert first.value.status == "applied"
    second = applier.apply(change, permit)
    assert isinstance(second, Ok)
    assert second.value.status == "already_applied"

    applier.state["Out.md"] = b"external edit"
    third = applier.apply(change, permit)
    assert isinstance(third, Err)
    assert third.error.code == "RECOVERY_REQUIRED"


def test_foreign_permit_is_rejected() -> None:
    change, version, _, _, verifier, applier = setup()
    request = ApplyRequest(
        version=version,
        change_digest=version.digest,
        permission_scope=permission_scope(change),
        checkout=CHECKOUT,
        session_challenge="session-challenge",
    )
    forged = ApplyPermit._issue(request, lambda: Ok(None))
    result = applier.apply(change, forged)
    assert isinstance(result, Err)
    assert result.error.code == "APPROVAL_INVALID"
    assert applier.state == {}


def test_busy_and_recovery_propagate_without_retry() -> None:
    change, version, store, _, verifier, applier = setup()
    applier.busy = True
    busy = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=SESSION)
    assert isinstance(busy, Err)
    assert busy.error.code == "BUSY"
    assert applier.state == {}

    applier.busy = False
    applier.recovery = True
    recovery = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=SESSION)
    assert isinstance(recovery, Err)
    assert recovery.error.code == "RECOVERY_REQUIRED"
    assert applier.state == {}


def test_blocking_issue_blocks_apply() -> None:
    change, version, store, _, verifier, applier = setup(issues=(Issue("LOSSY", "blocking", "Out.md"),))
    result = apply_reviewed(version, proposals=store, verifier=verifier, applier=applier, session=SESSION)
    assert isinstance(result, Err)
    assert result.error.code == "APPROVAL_INVALID"
    assert applier.state == {}


def test_changed_proposal_is_stale() -> None:
    change = make_change()
    store = FakeProposalStore()
    version_result = store.save_draft(change)
    assert isinstance(version_result, Ok)
    version = version_result.value
    changed = make_change(revision_number=2, base_revision=Revision("different"))
    store.changes[("proposal-1", 1)] = changed
    result = apply_reviewed(
        ProposalVersion(ProposalId("proposal-1"), 1, version.digest),
        proposals=store,
        verifier=FakePermitVerifier(FakeReviewGateway()),
        applier=FakeChangeApplier(CHECKOUT, FakePermitVerifier(FakeReviewGateway()), {}),
        session=SESSION,
    )
    assert isinstance(result, Err)
    assert result.error.code == "APPROVAL_INVALID"
