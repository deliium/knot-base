"""Test-only subprocess worker: crash after a chosen applied step.

Never imported by production code. The parent test runs recovery through the ordinary
``VaultChangeApplier.recover`` path.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.review_support import build_fixture

from knot_base.adapters.apply_journal import ApplyJournal
from knot_base.adapters.change_applier import VaultChangeApplier
from knot_base.adapters.derived_store import DerivedStore
from knot_base.domain.changes import ApplyRequest, ProposalVersion, issue_permit
from knot_base.domain.results import Ok
from knot_base.domain.reviewed_changes import review_digest, review_scope


def main() -> int:
    vault = Path(sys.argv[1])
    state = Path(sys.argv[2])
    crash_after = int(sys.argv[3])
    mode = sys.argv[4] if len(sys.argv) > 4 else "after_step"
    fixture = build_fixture()
    if mode != "rollback_mid":
        for relative, content in fixture.files.items():
            path = vault / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    journal = ApplyJournal(DerivedStore(state), vault)
    applier = VaultChangeApplier(
        journal,
        vault,
        state_root_id="state-root",
        read_blob=lambda ref: Ok(fixture.blobs[str(ref.key)]),
        transaction_id=lambda: "txn-crash",
    )
    change = fixture.change()
    digest = review_digest(change)
    request = ApplyRequest(
        version=ProposalVersion(change.proposal_id, change.revision_number, digest),
        change_digest=digest,
        permission_scope=("note", "attachment", "metadata"),
        checkout=change.checkout,
        session_challenge="crash",
        reviewed_digest=digest,
        reviewed_scope=review_scope(change),
    )
    permit = issue_permit(request, lambda: Ok(None))
    if mode == "rollback_mid":
        original_restore = applier._restore_step
        restored = {"count": 0}

        def crash_during_rollback(root_fd, transaction_id, step):  # type: ignore[no-untyped-def]
            result = original_restore(root_fd, transaction_id, step)
            restored["count"] += 1
            if restored["count"] >= 1:
                os._exit(9)
            return result

        applier._restore_step = crash_during_rollback  # type: ignore[method-assign]
        applier.recover("txn-crash", "rollback")
        return 0

    original_execute = applier._execute_one
    original_event = journal.append_event

    def crash_before_step(root_fd, manifest, operation):  # type: ignore[no-untyped-def]
        if operation.ordinal == crash_after:
            os._exit(9)
        return original_execute(root_fd, manifest, operation)

    def crash_after_step(root_fd, manifest, operation):  # type: ignore[no-untyped-def]
        result = original_execute(root_fd, manifest, operation)
        if operation.ordinal == crash_after:
            os._exit(9)
        return result

    def crash_after_done(transaction_id, sequence, event):  # type: ignore[no-untyped-def]
        result = original_event(transaction_id, sequence, event)
        if event.kind == "STEP_DONE" and event.ordinal == crash_after:
            os._exit(9)
        return result

    if mode == "before_step":
        applier._execute_one = crash_before_step  # type: ignore[method-assign]
    elif mode == "after_done":
        journal.append_event = crash_after_done  # type: ignore[method-assign]
    elif mode == "after_step":
        applier._execute_one = crash_after_step  # type: ignore[method-assign]
    result = applier.apply_reviewed(change, permit)
    if mode == "after_commit" and isinstance(result, Ok):
        os._exit(9)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
