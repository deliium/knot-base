from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from tests.review_support import build_fixture

from knot_base.adapters.apply_journal import ApplyJournal
from knot_base.adapters.change_applier import VaultChangeApplier
from knot_base.adapters.derived_store import DerivedStore
from knot_base.domain.changes import ApplyRequest, ProposalVersion, issue_permit
from knot_base.domain.identity import ContentHash, VaultRelativePath
from knot_base.domain.results import Err, Error, Ok
from knot_base.domain.reviewed_changes import review_digest, review_scope
from knot_base.domain.transactions import TxnEvent, TxnManifest, TxnStep


def _materialize(vault: Path, files: dict[str, bytes], blobs: dict[str, bytes]) -> None:
    for relative, content in files.items():
        path = vault / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    assert blobs


def _applier(tmp_path: Path, vault: Path, blobs: dict[str, bytes], txn: str = "txn-test"):  # type: ignore[no-untyped-def]
    journal = ApplyJournal(DerivedStore(tmp_path / "state"), vault)
    applier = VaultChangeApplier(
        journal,
        vault,
        state_root_id="state-root",
        read_blob=lambda ref: Ok(blobs[str(ref.key)]),
        transaction_id=lambda: txn,
    )
    return applier, journal


def _permit(change, *, digest=None):  # type: ignore[no-untyped-def]
    actual = review_digest(change)
    digest = digest or actual
    request = ApplyRequest(
        version=ProposalVersion(change.proposal_id, change.revision_number, digest),
        change_digest=digest,
        permission_scope=("note", "attachment", "metadata"),
        checkout=change.checkout,
        session_challenge="challenge",
        reviewed_digest=digest,
        reviewed_scope=review_scope(change),
    )
    return issue_permit(request, lambda: Ok(None))


def test_apply_writes_only_approved_effects_and_finalizes(tmp_path: Path) -> None:
    fixture = build_fixture()
    vault = tmp_path / "vault"
    vault.mkdir()
    _materialize(vault, fixture.files, fixture.blobs)
    applier, _journal = _applier(tmp_path, vault, fixture.blobs)
    change = fixture.change()
    receipt = applier.apply_reviewed(change, _permit(change))
    assert isinstance(receipt, Ok), receipt
    assert receipt.value.status == "applied"
    assert (vault / "notes/a.md").read_bytes() == fixture.blobs[str(fixture.operations[0].blob.key)]  # type: ignore[union-attr]
    assert (vault / "notes/b.md").exists()
    assert not (vault / "notes/c.md").exists()
    assert (vault / "attachments/file.bin").exists()
    status = applier.recover("txn-test", "status")
    assert isinstance(status, Ok)
    assert status.value.state == "COMMITTED"
    final = applier.recover("txn-test", "finalize")
    assert isinstance(final, Ok)
    assert not (vault / ".kb-txn").exists()


def test_foreign_approval_never_writes(tmp_path: Path) -> None:
    fixture = build_fixture()
    vault = tmp_path / "vault"
    vault.mkdir()
    _materialize(vault, fixture.files, fixture.blobs)
    applier, _journal = _applier(tmp_path, vault, fixture.blobs)
    change = fixture.change()
    original = (vault / "notes/a.md").read_bytes()
    result = applier.apply_reviewed(change, _permit(change, digest=ContentHash.of_bytes(b"other")))
    assert isinstance(result, Err)
    assert (vault / "notes/a.md").read_bytes() == original
    assert not (vault / ".kb-txn").exists()


def test_concurrent_edit_is_not_overwritten(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    fixture = build_fixture()
    vault = tmp_path / "vault"
    vault.mkdir()
    _materialize(vault, fixture.files, fixture.blobs)
    applier, journal = _applier(tmp_path, vault, fixture.blobs)
    original = journal.append_event
    foreign = b"---\nid: 11111111-1111-4111-8111-111111111111\n---\nforeign\n"

    def tamper(transaction_id, sequence, event):  # type: ignore[no-untyped-def]
        if event.kind == "STEP_INTENT" and event.ordinal == 0:
            (vault / "notes/a.md").write_bytes(foreign)
        return original(transaction_id, sequence, event)

    monkeypatch.setattr(journal, "append_event", tamper)
    result = applier.apply_reviewed(fixture.change(), _permit(fixture.change()))
    assert isinstance(result, Err)
    assert (vault / "notes/a.md").read_bytes() == foreign
    assert not (vault / "notes/b.md").exists()


def test_disk_failure_before_effects_preserves_files(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    fixture = build_fixture()
    vault = tmp_path / "vault"
    vault.mkdir()
    _materialize(vault, fixture.files, fixture.blobs)
    applier, _journal = _applier(tmp_path, vault, fixture.blobs)
    original = (vault / "notes/a.md").read_bytes()

    from knot_base.adapters import change_applier as applier_module

    real = applier_module.write_noreplace
    calls = {"count": 0}

    def fail_once(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["count"] += 1
        if calls["count"] == 1:
            return Err(Error("IO_FAILURE"))
        return real(*args, **kwargs)

    monkeypatch.setattr(applier_module, "write_noreplace", fail_once)
    result = applier.apply_reviewed(fixture.change(), _permit(fixture.change()))
    assert isinstance(result, Err)
    recovered = applier.recover("txn-test", "rollback")
    assert isinstance(recovered, Ok), recovered
    assert (vault / "notes/a.md").read_bytes() == original
    assert not (vault / "notes/b.md").exists()


def test_foreign_scratch_blocks(tmp_path: Path) -> None:
    fixture = build_fixture()
    vault = tmp_path / "vault"
    vault.mkdir()
    _materialize(vault, fixture.files, fixture.blobs)
    (vault / ".kb-txn").mkdir()
    (vault / ".kb-txn" / "foreign").write_bytes(b"do not adopt")
    applier, _journal = _applier(tmp_path, vault, fixture.blobs)
    result = applier.apply_reviewed(fixture.change(), _permit(fixture.change()))
    assert isinstance(result, Err)
    assert (vault / ".kb-txn" / "foreign").read_bytes() == b"do not adopt"
    assert (vault / "notes/a.md").read_bytes() == fixture.files["notes/a.md"]


def _run_worker(vault: Path, state: Path, crash_after: int, mode: str) -> subprocess.CompletedProcess[str]:
    worker = Path(__file__).resolve().parents[1] / "fault_injection_worker.py"
    return subprocess.run(
        [sys.executable, str(worker), str(vault), str(state), str(crash_after), mode],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
    )


def _recover_applier(vault: Path, state: Path):
    journal = ApplyJournal(DerivedStore(state), vault)
    return VaultChangeApplier(
        journal,
        vault,
        state_root_id="state-root",
        read_blob=lambda _ref: Err(Error("UNAVAILABLE")),
        transaction_id=lambda: "unused",
    )


@pytest.mark.parametrize("mode", ["before_step", "after_step", "after_done"])
def test_subprocess_crash_at_step_barriers_is_recoverable(tmp_path: Path, mode: str) -> None:
    fixture = build_fixture()
    vault = tmp_path / "vault"
    vault.mkdir()
    state = tmp_path / "state"
    completed = _run_worker(vault, state, 0, mode)
    assert completed.returncode == 9, (completed.returncode, completed.stdout, completed.stderr)
    applier = _recover_applier(vault, state)
    status = applier.recover("txn-crash", "status")
    assert isinstance(status, Ok)
    assert status.value.state == "APPLYING"
    recovered = applier.recover("txn-crash", "rollback")
    assert isinstance(recovered, Ok), recovered
    assert (vault / "notes/a.md").read_bytes() == fixture.files["notes/a.md"]
    assert not (vault / "notes/b.md").exists()
    finalized = applier.recover("txn-crash", "finalize")
    assert isinstance(finalized, Ok), finalized
    assert not (vault / ".kb-txn").exists()


def test_subprocess_crash_after_commit_finalizes_only(tmp_path: Path) -> None:
    fixture = build_fixture()
    vault = tmp_path / "vault"
    vault.mkdir()
    state = tmp_path / "state"
    completed = _run_worker(vault, state, 0, "after_commit")
    assert completed.returncode == 9, (completed.returncode, completed.stdout, completed.stderr)
    applier = _recover_applier(vault, state)
    status = applier.recover("txn-crash", "status")
    assert isinstance(status, Ok)
    assert status.value.state == "COMMITTED"
    finalized = applier.recover("txn-crash", "finalize")
    assert isinstance(finalized, Ok), finalized
    assert (vault / "notes/b.md").exists()
    assert not (vault / ".kb-txn").exists()
    assert fixture.files["notes/a.md"] != (vault / "notes/a.md").read_bytes()


def test_interrupted_rollback_resumes(tmp_path: Path) -> None:
    fixture = build_fixture()
    vault = tmp_path / "vault"
    vault.mkdir()
    state = tmp_path / "state"
    assert _run_worker(vault, state, 0, "after_step").returncode == 9
    assert _run_worker(vault, state, 0, "rollback_mid").returncode == 9
    applier = _recover_applier(vault, state)
    recovered = applier.recover("txn-crash", "rollback")
    assert isinstance(recovered, Ok), recovered
    assert (vault / "notes/a.md").read_bytes() == fixture.files["notes/a.md"]


def test_interrupted_step_is_restored_by_rollback(tmp_path: Path) -> None:
    fixture = build_fixture()
    vault = tmp_path / "vault"
    vault.mkdir()
    _materialize(vault, fixture.files, fixture.blobs)
    applier, journal = _applier(tmp_path, vault, fixture.blobs)
    before = fixture.files["notes/a.md"]
    after = fixture.blobs[str(fixture.operations[0].blob.key)]  # type: ignore[union-attr]
    manifest = TxnManifest(
        version=1,
        transaction_id="txn-test",
        proposal_id=fixture.change().proposal_id,
        revision_number=1,
        review_digest=review_digest(fixture.change()),
        checkout=fixture.change().checkout,
        checkpoint_digest=ContentHash.of_bytes(b"checkpoint"),
        state_root_id="state-root",
        steps=(
            TxnStep(
                ordinal=0,
                op_id="op-0",
                kind="EDIT",
                target=VaultRelativePath("notes/a.md"),
                preimage_key="transactions/txn-test/pre/0",
                postimage_key="transactions/txn-test/post/0",
                before_hash=ContentHash.of_bytes(before),
                after_hash=ContentHash.of_bytes(after),
            ),
        ),
    )
    assert isinstance(journal.begin(manifest), Ok)
    assert isinstance(journal.stage_preimage("txn-test", 0, before), Ok)
    assert isinstance(journal.stage_postimage("txn-test", 0, after), Ok)
    # Simulate a crash after the forward rename.
    (vault / "notes/a.md").write_bytes(after)
    assert isinstance(journal.append_event("txn-test", 1, TxnEvent(1, "PREPARED", ordinal=0, op_id="op-0")), Ok)
    assert isinstance(journal.append_event("txn-test", 2, TxnEvent(2, "STEP_INTENT", ordinal=0, op_id="op-0")), Ok)
    assert isinstance(journal.append_event("txn-test", 3, TxnEvent(3, "STEP_DONE", ordinal=0, op_id="op-0")), Ok)
    recovered = applier.recover("txn-test", "rollback")
    assert isinstance(recovered, Ok), recovered
    assert recovered.value.state == "ROLLED_BACK"
    assert (vault / "notes/a.md").read_bytes() == before
