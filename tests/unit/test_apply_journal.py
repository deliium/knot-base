from __future__ import annotations

from pathlib import Path

from knot_base.adapters.apply_journal import ApplyJournal
from knot_base.adapters.derived_store import DerivedStore
from knot_base.domain.changes import CheckoutBinding
from knot_base.domain.identity import ContentHash, ProposalId, VaultFingerprint, VaultRelativePath
from knot_base.domain.results import Err, Ok
from knot_base.domain.transactions import TxnEvent, TxnManifest, TxnStep


def _manifest() -> TxnManifest:
    return TxnManifest(
        version=1,
        transaction_id="txn-fixture",
        proposal_id=ProposalId("proposal"),
        revision_number=1,
        review_digest=ContentHash.of_bytes(b"review"),
        checkout=CheckoutBinding(VaultFingerprint("c" * 64), 1, 2),
        checkpoint_digest=ContentHash.of_bytes(b"checkpoint"),
        state_root_id="state-root",
        steps=(
            TxnStep(
                ordinal=0,
                op_id="op-0",
                kind="CREATE",
                target=VaultRelativePath("notes/new.md"),
                preimage_key=None,
                postimage_key="transactions/txn-fixture/post/0",
                before_hash=None,
                after_hash=ContentHash.of_bytes(b"new"),
            ),
        ),
    )


def test_journal_is_ordered_no_clobber_and_replayable(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    journal = ApplyJournal(DerivedStore(tmp_path / "state"), vault)
    manifest = _manifest()
    assert isinstance(journal.begin(manifest), Ok)
    assert (vault / ".kb-txn" / "marker").exists()
    assert isinstance(journal.stage_preimage(manifest.transaction_id, 0, b"before"), Ok)
    assert isinstance(journal.stage_postimage(manifest.transaction_id, 0, b"after"), Ok)
    assert journal.read_preimage(manifest.transaction_id, 0, 64).value == b"before"  # type: ignore[union-attr]
    assert journal.read_postimage(manifest.transaction_id, 0, 64).value == b"after"  # type: ignore[union-attr]
    assert isinstance(journal.stage_scratch_postimage(manifest.transaction_id, 0, b"after"), Ok)
    assert journal.read_scratch_postimage(manifest.transaction_id, 0, 64).value == b"after"  # type: ignore[union-attr]
    assert (vault / ".kb-txn" / "staging" / manifest.transaction_id / "00000000").read_bytes() == b"after"
    prepared = TxnEvent(1, "PREPARED", ordinal=0, op_id="op-0")
    assert isinstance(journal.append_event(manifest.transaction_id, 1, prepared), Ok)
    assert isinstance(journal.append_event(manifest.transaction_id, 1, prepared), Ok)
    assert isinstance(journal.append_event(manifest.transaction_id, 1, TxnEvent(1, "PREPARED")), Err)
    assert isinstance(journal.append_event(manifest.transaction_id, 2, TxnEvent(2, "COMMITTED")), Ok)
    state = journal.read_verified_journal(manifest.transaction_id)
    assert isinstance(state, Ok)
    assert state.value.state == "COMMITTED"
    assert state.value.committed is True
    assert [event.sequence for event in state.value.events] == [0, 1, 2]


def test_second_begin_cannot_clobber(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    journal = ApplyJournal(DerivedStore(tmp_path / "state"), vault)
    assert isinstance(journal.begin(_manifest()), Ok)
    assert isinstance(journal.begin(_manifest()), Err)


def test_gapped_journal_is_refused(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    journal = ApplyJournal(DerivedStore(tmp_path / "state"), vault)
    manifest = _manifest()
    assert isinstance(journal.begin(manifest), Ok)
    assert isinstance(journal.append_event(manifest.transaction_id, 5, TxnEvent(5, "COMMITTED")), Ok)
    assert isinstance(journal.read_verified_journal(manifest.transaction_id), Err)
