"""The sole trusted writer for reviewed changes and restricted recovery."""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
from collections.abc import Callable
from pathlib import Path

from knot_base.adapters.apply_journal import ApplyJournal
from knot_base.domain.changes import ApplyPermit, ApplyReceipt, revision_digest
from knot_base.domain.identity import ContentHash, Revision, VaultRelativePath
from knot_base.domain.records import BlobRef
from knot_base.domain.results import Err, Ok, Result, err, ok
from knot_base.domain.reviewed_changes import (
    FileEffect,
    ReviewedChangeSet,
    ReviewedOperation,
    review_digest,
    review_scope,
)
from knot_base.domain.transactions import (
    RecoveryStatus,
    TxnEvent,
    TxnManifest,
    TxnStateView,
    TxnStep,
    is_terminal,
)
from knot_base.runtime.transaction_fs import (
    ensure_directory,
    fsync_directory,
    open_subdirectory,
    read_at,
    remove_file,
    rename_noreplace,
    write_noreplace,
)
from knot_base.runtime.vault_coordination import RESERVED_SCRATCH

_MAX_FILE = 256 * 1024 * 1024
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class VaultChangeApplier:
    def __init__(
        self,
        journal: ApplyJournal,
        vault_root: Path,
        *,
        state_root_id: str,
        read_blob: Callable[[BlobRef], Result[bytes]],
        transaction_id: Callable[[], str] | None = None,
    ) -> None:
        self._journal = journal
        self._root = vault_root
        self._state_root_id = state_root_id
        self._read_blob = read_blob
        self._transaction_id = transaction_id or (lambda: secrets.token_hex(16))
        self._receipts: dict[str, ApplyReceipt] = {}

    def apply_reviewed(self, change: ReviewedChangeSet, permit: ApplyPermit) -> Result[ApplyReceipt]:
        digest = review_digest(change)
        request = permit.request
        if (
            request.reviewed_digest != digest
            or request.version.digest != digest
            or request.checkout != change.checkout
            or request.reviewed_scope != review_scope(change)
        ):
            return err("APPROVAL_INVALID")
        claimed = permit.claim()
        if isinstance(claimed, Err):
            return claimed
        transaction_id = self._transaction_id()
        prepared = self._prepare(change, digest, transaction_id)
        if isinstance(prepared, Err):
            return prepared
        manifest = prepared.value
        try:
            root_fd = os.open(self._root, _DIR_FLAGS)
        except OSError:
            return err("UNSAFE_PATH")
        try:
            for event, sequence in ((TxnEvent(1, "PREPARED", detail=manifest.transaction_id), 1),):
                appended = self._journal.append_event(manifest.transaction_id, sequence, event)
                if isinstance(appended, Err):
                    return appended
            for operation in change.operations:
                applied = self._execute(root_fd, manifest, operation)
                if isinstance(applied, Err):
                    return applied
            resulting = _resulting_revision(change)
            committed = self._journal.append_event(
                manifest.transaction_id,
                len(change.operations) * 2 + 2,
                TxnEvent(len(change.operations) * 2 + 2, "COMMITTED", detail=str(resulting)),
            )
            if isinstance(committed, Err):
                return committed
            receipt = ApplyReceipt(
                change_digest=digest,
                status="applied",
                resulting_revision=Revision(str(resulting)),
            )
            self._receipts[str(review_digest(change))] = receipt
            return ok(receipt)
        finally:
            os.close(root_fd)

    def _prepare(
        self,
        change: ReviewedChangeSet,
        digest: ContentHash,
        transaction_id: str,
    ) -> Result[TxnManifest]:
        steps: list[TxnStep] = []
        preimages: dict[int, bytes] = {}
        postimages: dict[int, bytes] = {}
        for operation in change.operations:
            if operation.before is not None:
                read = self._read_live(operation.before.path)
                if isinstance(read, Err):
                    return read
                if ContentHash.of_bytes(read.value) != operation.before.content_hash:
                    return err("STALE_REVISION")
                preimages[operation.ordinal] = read.value
            if operation.blob is not None:
                blob = self._read_blob(operation.blob)
                if isinstance(blob, Err):
                    return blob
                if ContentHash.of_bytes(blob.value) != operation.blob.content_hash:
                    return err("IO_FAILURE")
                postimages[operation.ordinal] = blob.value
            steps.append(
                TxnStep(
                    ordinal=operation.ordinal,
                    op_id=operation.op_id.value if operation.op_id is not None else str(operation.ordinal),
                    kind=operation.kind,
                    target=operation.target,
                    preimage_key=f"transactions/{transaction_id}/pre/{operation.ordinal}"
                    if operation.before is not None
                    else None,
                    postimage_key=f"transactions/{transaction_id}/post/{operation.ordinal}"
                    if operation.blob is not None
                    else None,
                    before_hash=operation.before.content_hash if operation.before is not None else None,
                    after_hash=operation.after.content_hash if operation.after is not None else None,
                )
            )
        manifest = TxnManifest(
            version=1,
            transaction_id=transaction_id,
            proposal_id=change.proposal_id,
            revision_number=change.revision_number,
            review_digest=digest,
            checkout=change.checkout,
            checkpoint_digest=_checkpoint(change),
            state_root_id=self._state_root_id,
            steps=tuple(steps),
        )
        required = sum(len(content) for content in postimages.values())
        try:
            stats = os.statvfs(self._root)
            if stats.f_bavail * stats.f_frsize < required + 1024 * 1024:
                return err("IO_FAILURE")
        except OSError:
            return err("IO_FAILURE")
        for ordinal, content in preimages.items():
            staged = self._journal.stage_preimage(transaction_id, ordinal, content)
            if isinstance(staged, Err):
                return staged
        for ordinal, content in postimages.items():
            staged = self._journal.stage_postimage(transaction_id, ordinal, content)
            if isinstance(staged, Err):
                return staged
        begun = self._journal.begin(manifest)
        if isinstance(begun, Err):
            return begun
        for ordinal, content in postimages.items():
            scratch = self._journal.stage_scratch_postimage(transaction_id, ordinal, content)
            if isinstance(scratch, Err):
                self._abort_no_effect(manifest)
                return scratch
        return ok(manifest)

    def _abort_no_effect(self, manifest: TxnManifest) -> None:
        event = TxnEvent(1, "ABORTED_NO_EFFECT")
        self._journal.append_event(manifest.transaction_id, 1, event)
        _cleanup_marker(self._root, manifest.transaction_id)

    def _read_live(self, path: VaultRelativePath) -> Result[bytes]:
        try:
            root_fd = os.open(self._root, _DIR_FLAGS)
        except OSError:
            return err("UNSAFE_PATH")
        try:
            parent = _ensure_parent(root_fd, path)
            if isinstance(parent, Err):
                return parent
            parent_fd, name = parent.value
            try:
                return read_at(parent_fd, name, limit=_MAX_FILE)
            finally:
                os.close(parent_fd)
        finally:
            os.close(root_fd)

    def _execute(self, root_fd: int, manifest: TxnManifest, operation: ReviewedOperation) -> Result[None]:
        sequence = operation.ordinal * 2 + 2
        intent = TxnEvent(
            sequence, "STEP_INTENT", ordinal=operation.ordinal, op_id=manifest.steps[operation.ordinal].op_id
        )
        appended = self._journal.append_event(manifest.transaction_id, sequence, intent)
        if isinstance(appended, Err):
            return appended
        executed = self._execute_one(root_fd, manifest, operation)
        if isinstance(executed, Err):
            return executed
        done = TxnEvent(
            sequence + 1,
            "STEP_DONE",
            ordinal=operation.ordinal,
            op_id=manifest.steps[operation.ordinal].op_id,
        )
        return self._journal.append_event(manifest.transaction_id, sequence + 1, done)

    def _execute_one(self, root_fd: int, manifest: TxnManifest, operation: ReviewedOperation) -> Result[None]:
        if operation.kind in {"CREATE", "ATTACH", "PUBLISH_METADATA"}:
            postimage = self._postimage(manifest, operation)
            if isinstance(postimage, Err):
                return postimage
            return self._write_new(root_fd, operation.target, postimage.value)
        if operation.kind in {"EDIT", "RELINK"}:
            checked = self._verify_current(operation.target, operation.before)
            if isinstance(checked, Err):
                return checked
            quarantined = self._quarantine(root_fd, operation.target, manifest.transaction_id, operation.ordinal)
            if isinstance(quarantined, Err):
                return quarantined
            postimage = self._postimage(manifest, operation)
            if isinstance(postimage, Err):
                return postimage
            return self._write_new(root_fd, operation.target, postimage.value)
        if operation.kind in {"MOVE", "ARCHIVE"}:
            assert operation.source_path is not None
            checked = self._verify_current(operation.source_path, operation.before)
            if isinstance(checked, Err):
                return checked
            postimage = self._postimage(manifest, operation)
            if isinstance(postimage, Err):
                return postimage
            written = self._write_new(root_fd, operation.target, postimage.value)
            if isinstance(written, Err):
                return written
            return self._quarantine(root_fd, operation.source_path, manifest.transaction_id, operation.ordinal)
        if operation.kind == "DELETE":
            checked = self._verify_current(operation.target, operation.before)
            if isinstance(checked, Err):
                return checked
            return self._quarantine(root_fd, operation.target, manifest.transaction_id, operation.ordinal)
        return err("INVALID_ARGUMENT")

    def _verify_current(self, path: VaultRelativePath, before: FileEffect | None) -> Result[None]:
        if before is None:
            return err("INVALID_ARGUMENT")
        expected = before.content_hash
        current = self._read_live(path)
        if isinstance(current, Err):
            return current
        if ContentHash.of_bytes(current.value) != expected:
            return err("STALE_REVISION")
        return ok(None)

    def _postimage(self, manifest: TxnManifest, operation: ReviewedOperation) -> Result[bytes]:
        scratch = self._journal.read_scratch_postimage(manifest.transaction_id, operation.ordinal, _MAX_FILE)
        if isinstance(scratch, Err):
            return scratch
        if scratch.value is not None:
            return ok(scratch.value)
        staged = self._journal.read_postimage(manifest.transaction_id, operation.ordinal, _MAX_FILE)
        if isinstance(staged, Err):
            return staged
        if staged.value is not None:
            return ok(staged.value)
        if operation.before is not None and operation.after is not None:
            pre = self._journal.read_preimage(manifest.transaction_id, operation.ordinal, _MAX_FILE)
            if isinstance(pre, Err):
                return pre
            if pre.value is not None:
                return ok(pre.value)
        return err("IO_FAILURE")

    def _write_new(self, root_fd: int, target: VaultRelativePath, content: bytes) -> Result[None]:
        parent = _ensure_parent(root_fd, target)
        if isinstance(parent, Err):
            return parent
        parent_fd, name = parent.value
        try:
            written = write_noreplace(parent_fd, name, content)
            if isinstance(written, Err):
                return written
            return fsync_directory(parent_fd)
        finally:
            os.close(parent_fd)

    def _quarantine(self, root_fd: int, target: VaultRelativePath, transaction_id: str, ordinal: int) -> Result[None]:
        parent = _ensure_parent(root_fd, target)
        if isinstance(parent, Err):
            return parent
        parent_fd, name = parent.value
        quarantine = _ensure_quarantine(root_fd, transaction_id)
        if isinstance(quarantine, Err):
            os.close(parent_fd)
            return quarantine
        quarantine_fd = quarantine.value
        try:
            moved = rename_noreplace(parent_fd, name, quarantine_fd, f"{ordinal:08d}")
            if isinstance(moved, Err):
                return moved
            fsync_directory(parent_fd)
            return fsync_directory(quarantine_fd)
        finally:
            os.close(parent_fd)
            os.close(quarantine_fd)

    def recover(self, transaction_id: str, action: str) -> Result[RecoveryStatus]:
        state = self._journal.read_verified_journal(transaction_id)
        if isinstance(state, Err):
            return state
        view = state.value
        if action == "status":
            return ok(_status(view))
        if action == "finalize":
            if not is_terminal(view.state):
                return err("RECOVERY_REQUIRED")
            _cleanup_marker(self._root, transaction_id)
            return ok(_status(view))
        if action != "rollback":
            return err("INVALID_ARGUMENT")
        if view.committed or view.state in {"COMMITTED", "ROLLED_BACK"}:
            return err("APPROVAL_INVALID")
        rolled = self._rollback(transaction_id, view)
        if isinstance(rolled, Err):
            return rolled
        final = self._journal.read_verified_journal(transaction_id)
        if isinstance(final, Err):
            return final
        return ok(_status(final.value))

    def _rollback(self, transaction_id: str, view: TxnStateView) -> Result[None]:
        try:
            root_fd = os.open(self._root, _DIR_FLAGS)
        except OSError:
            return err("UNSAFE_PATH")
        executed = {event.ordinal for event in view.events if event.kind == "STEP_INTENT" and event.ordinal is not None}
        try:
            for step in reversed(view.manifest.steps):
                if step.ordinal not in executed:
                    continue
                intent = TxnEvent(
                    _next_sequence(view),
                    "ROLLBACK_INTENT",
                    ordinal=step.ordinal,
                    op_id=step.op_id,
                )
                appended = self._journal.append_event(transaction_id, intent.sequence, intent)
                if isinstance(appended, Err):
                    return appended
                restored = self._restore_step(root_fd, transaction_id, step)
                if isinstance(restored, Err):
                    return restored
                view = TxnStateView(
                    manifest=view.manifest,
                    events=(*view.events, intent, TxnEvent(intent.sequence + 1, "ROLLBACK_DONE")),
                    state="ROLLING_BACK",
                    committed=False,
                )
                done = TxnEvent(intent.sequence + 1, "ROLLBACK_DONE", ordinal=step.ordinal, op_id=step.op_id)
                appended = self._journal.append_event(transaction_id, done.sequence, done)
                if isinstance(appended, Err):
                    return appended
            final = TxnEvent(_next_sequence(view), "ROLLED_BACK")
            return self._journal.append_event(transaction_id, final.sequence, final)
        finally:
            os.close(root_fd)

    def _restore_step(self, root_fd: int, transaction_id: str, step: TxnStep) -> Result[None]:
        target = step.target
        parent = _ensure_parent(root_fd, target)
        if isinstance(parent, Err):
            return parent
        parent_fd, name = parent.value
        try:
            current = read_at(parent_fd, name, limit=_MAX_FILE)
            if isinstance(current, Ok):
                current_hash = ContentHash.of_bytes(current.value)
                if step.before_hash is not None and current_hash == step.before_hash:
                    return ok(None)
                if step.after_hash is None or current_hash != step.after_hash:
                    return err("RECOVERY_REQUIRED")
                removed = remove_file(parent_fd, name)
                if isinstance(removed, Err):
                    return removed
            if step.preimage_key is not None:
                preimage = self._journal.read_preimage(transaction_id, step.ordinal, _MAX_FILE)
                if isinstance(preimage, Err):
                    return preimage
                if preimage.value is None:
                    return err("RECOVERY_REQUIRED")
                if step.before_hash is not None and ContentHash.of_bytes(preimage.value) != step.before_hash:
                    return err("RECOVERY_REQUIRED")
                restored = write_noreplace(parent_fd, name, preimage.value)
                if isinstance(restored, Err):
                    return restored
            elif isinstance(current, Err) and current.error.code != "NOT_FOUND":
                return err("RECOVERY_REQUIRED")
            return fsync_directory(parent_fd)
        finally:
            os.close(parent_fd)


def _ensure_parent(root_fd: int, target: VaultRelativePath) -> Result[tuple[int, str]]:
    descriptor = os.dup(root_fd)
    try:
        for part in target.parts[:-1]:
            try:
                next_descriptor = os.open(part, _DIR_FLAGS, dir_fd=descriptor)
            except FileNotFoundError:
                created = ensure_directory(descriptor, part)
                if isinstance(created, Err):
                    return created
                opened = open_subdirectory(descriptor, part)
                if isinstance(opened, Err):
                    return opened
                next_descriptor = opened.value
            except OSError:
                return err("UNSAFE_PATH")
            os.close(descriptor)
            descriptor = next_descriptor
        result = ok((descriptor, target.parts[-1]))
        descriptor = -1
        return result
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _ensure_quarantine(root_fd: int, transaction_id: str) -> Result[int]:
    scratch = open_subdirectory(root_fd, RESERVED_SCRATCH)
    if isinstance(scratch, Err):
        return scratch
    current = scratch.value
    try:
        for part in ("quarantine", transaction_id):
            created = ensure_directory(current, part)
            if isinstance(created, Err):
                return created
            opened = open_subdirectory(current, part)
            if isinstance(opened, Err):
                return opened
            os.close(current)
            current = opened.value
        result = ok(current)
        current = -1
        return result
    finally:
        if current >= 0:
            os.close(current)


def _checkpoint(change: ReviewedChangeSet) -> ContentHash:
    return ContentHash(
        hashlib.sha256(
            b"knot-base:txn-checkpoint:v1\x00"
            + review_digest(change).value.encode("ascii")
            + str(len(change.operations)).encode("ascii")
        ).hexdigest()
    )


def _resulting_revision(change: ReviewedChangeSet) -> Revision:
    entries = [
        (operation.after.path, operation.after.content_hash)
        for operation in change.operations
        if operation.after is not None
    ]
    return revision_digest(entries, "v1-06-apply")


def _status(view: TxnStateView) -> RecoveryStatus:
    return RecoveryStatus(
        transaction_id=view.manifest.transaction_id,
        state=view.state,
        committed=view.committed,
        durability_uncertain=False,
        detail=str(len(view.events)),
    )


def _next_sequence(view: TxnStateView) -> int:
    return max((event.sequence for event in view.events), default=-1) + 1


def _cleanup_marker(root: Path, transaction_id: str) -> None:
    try:
        root_fd = os.open(root, _DIR_FLAGS)
    except OSError:
        return
    try:
        scratch = open_subdirectory(root_fd, RESERVED_SCRATCH)
        if isinstance(scratch, Err):
            return
        marker_fd = scratch.value
        try:
            marker = read_at(marker_fd, "marker", limit=4096)
            if isinstance(marker, Ok) and transaction_id.encode("ascii") in marker.value:
                staging = open_subdirectory(marker_fd, "staging")
                if isinstance(staging, Ok):
                    try:
                        owned = open_subdirectory(staging.value, transaction_id)
                        if isinstance(owned, Ok):
                            try:
                                for entry in os.scandir(owned.value):
                                    if entry.is_file(follow_symlinks=False):
                                        with contextlib.suppress(OSError):
                                            os.unlink(entry.name, dir_fd=owned.value)
                            finally:
                                os.close(owned.value)
                            with contextlib.suppress(OSError):
                                os.rmdir(transaction_id, dir_fd=staging.value)
                    finally:
                        os.close(staging.value)
                with contextlib.suppress(OSError):
                    os.rmdir("staging", dir_fd=marker_fd)
                quarantine = open_subdirectory(marker_fd, "quarantine")
                if isinstance(quarantine, Ok):
                    try:
                        owned = open_subdirectory(quarantine.value, transaction_id)
                        if isinstance(owned, Ok):
                            try:
                                for entry in os.scandir(owned.value):
                                    if entry.is_file(follow_symlinks=False):
                                        with contextlib.suppress(OSError):
                                            os.unlink(entry.name, dir_fd=owned.value)
                            finally:
                                os.close(owned.value)
                            with contextlib.suppress(OSError):
                                os.rmdir(transaction_id, dir_fd=quarantine.value)
                        with contextlib.suppress(OSError):
                            os.rmdir("quarantine", dir_fd=marker_fd)
                    finally:
                        os.close(quarantine.value)
                with contextlib.suppress(OSError):
                    os.unlink("marker", dir_fd=marker_fd)
        finally:
            os.close(marker_fd)
        with contextlib.suppress(OSError):
            os.rmdir(RESERVED_SCRATCH, dir_fd=root_fd)
    finally:
        os.close(root_fd)


__all__ = ["VaultChangeApplier"]
