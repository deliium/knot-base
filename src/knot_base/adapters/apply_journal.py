"""Durable, no-clobber transaction journal and staged pre/postimages.

The journal lives under private XDG state. Its evidence is never Git-synchronized and
never replaces canonical vault truth.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from knot_base.domain.changes import CheckoutBinding
from knot_base.domain.identity import CacheKey, ContentHash, ProposalId
from knot_base.domain.results import Err, Result, err, ok
from knot_base.domain.transactions import (
    TxnEvent,
    TxnManifest,
    TxnStateView,
    TxnStep,
    state_from_events,
)
from knot_base.ports import DerivedArtifactStore
from knot_base.runtime.transaction_fs import (
    ensure_directory,
    fsync_directory,
    open_subdirectory,
    read_at,
    write_noreplace,
)
from knot_base.runtime.vault_coordination import RESERVED_SCRATCH

MAX_TXN_RECORD_BYTES = 256 * 1024
MAX_TXN_EVENTS = 10_000
_DICT_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _manifest_key(transaction_id: str) -> CacheKey:
    return CacheKey(f"transactions/{transaction_id}/manifest")


def _event_key(transaction_id: str, sequence: int) -> CacheKey:
    return CacheKey(f"transactions/{transaction_id}/events/{sequence:010d}")


def _preimage_key(transaction_id: str, ordinal: int) -> CacheKey:
    return CacheKey(f"transactions/{transaction_id}/pre/{ordinal}")


def _postimage_key(transaction_id: str, ordinal: int) -> CacheKey:
    return CacheKey(f"transactions/{transaction_id}/post/{ordinal}")


def _manifest_payload(manifest: TxnManifest) -> dict[str, object]:
    return {
        "version": manifest.version,
        "transaction_id": manifest.transaction_id,
        "proposal_id": str(manifest.proposal_id),
        "revision_number": manifest.revision_number,
        "review_digest": manifest.review_digest.value,
        "checkout": {
            "fingerprint": manifest.checkout.fingerprint.value,
            "device": manifest.checkout.device,
            "inode": manifest.checkout.inode,
        },
        "checkpoint_digest": manifest.checkpoint_digest.value,
        "state_root_id": manifest.state_root_id,
        "steps": [
            {
                "ordinal": step.ordinal,
                "op_id": step.op_id,
                "kind": step.kind,
                "target": step.target.value,
                "preimage_key": step.preimage_key,
                "postimage_key": step.postimage_key,
                "before_hash": step.before_hash.value if step.before_hash is not None else None,
                "after_hash": step.after_hash.value if step.after_hash is not None else None,
            }
            for step in manifest.steps
        ],
    }


def _manifest_from_payload(payload: dict[str, object]) -> Result[TxnManifest]:
    from knot_base.domain.identity import VaultFingerprint, VaultRelativePath

    try:
        checkout_value = payload["checkout"]
        if not isinstance(checkout_value, dict):
            return err("IO_FAILURE")
        raw_steps = payload["steps"]
        if not isinstance(raw_steps, list) or len(raw_steps) > 1000:
            return err("IO_FAILURE")
        steps: list[TxnStep] = []
        for item in raw_steps:
            if not isinstance(item, dict):
                return err("IO_FAILURE")
            before = item.get("before_hash")
            after = item.get("after_hash")
            steps.append(
                TxnStep(
                    ordinal=int(str(item["ordinal"])),
                    op_id=str(item["op_id"]),
                    kind=str(item["kind"]),
                    target=VaultRelativePath(str(item["target"])),
                    preimage_key=str(item["preimage_key"]) if item.get("preimage_key") is not None else None,
                    postimage_key=str(item["postimage_key"]) if item.get("postimage_key") is not None else None,
                    before_hash=ContentHash(str(before)) if before is not None else None,
                    after_hash=ContentHash(str(after)) if after is not None else None,
                )
            )
        return ok(
            TxnManifest(
                version=int(str(payload["version"])),
                transaction_id=str(payload["transaction_id"]),
                proposal_id=ProposalId(str(payload["proposal_id"])),
                revision_number=int(str(payload["revision_number"])),
                review_digest=ContentHash(str(payload["review_digest"])),
                checkout=CheckoutBinding(
                    VaultFingerprint(str(checkout_value["fingerprint"])),
                    int(str(checkout_value["device"])),
                    int(str(checkout_value["inode"])),
                ),
                checkpoint_digest=ContentHash(str(payload["checkpoint_digest"])),
                state_root_id=str(payload["state_root_id"]),
                steps=tuple(steps),
            )
        )
    except (KeyError, TypeError, ValueError):
        return err("IO_FAILURE")


def _event_payload(event: TxnEvent) -> dict[str, object]:
    return {
        "sequence": event.sequence,
        "kind": event.kind,
        "ordinal": event.ordinal,
        "op_id": event.op_id,
        "detail": event.detail,
    }


def _event_from_payload(payload: dict[str, object]) -> Result[TxnEvent]:
    try:
        return ok(
            TxnEvent(
                sequence=int(str(payload["sequence"])),
                kind=payload["kind"],  # type: ignore[arg-type]
                ordinal=int(str(payload["ordinal"])) if payload.get("ordinal") is not None else None,
                op_id=str(payload["op_id"]) if payload.get("op_id") is not None else None,
                detail=str(payload.get("detail", "")),
            )
        )
    except (KeyError, TypeError, ValueError):
        return err("IO_FAILURE")


class ApplyJournal:
    def __init__(self, store: DerivedArtifactStore, vault_root: Path) -> None:
        self._store = store
        self._vault_root = vault_root

    def begin(self, manifest: TxnManifest) -> Result[None]:
        existing = self._store.read_json(_manifest_key(manifest.transaction_id), MAX_TXN_RECORD_BYTES)
        if isinstance(existing, Err):
            return existing
        if existing.value is not None:
            return err("DESTINATION_CONFLICT")
        written = self._store.write_json(
            _manifest_key(manifest.transaction_id),
            _manifest_payload(manifest),
            max_bytes=MAX_TXN_RECORD_BYTES,
        )
        if isinstance(written, Err):
            return written
        event = self.append_event(
            manifest.transaction_id,
            0,
            TxnEvent(0, "PREPARING", detail=manifest.state_root_id),
        )
        if isinstance(event, Err):
            return event
        return self._create_marker(manifest)

    def _create_marker(self, manifest: TxnManifest) -> Result[None]:
        try:
            root_fd = os.open(self._vault_root, _DICT_FLAGS)
        except OSError:
            return err("UNSAFE_PATH")
        try:
            created = True
            try:
                os.mkdir(RESERVED_SCRATCH, 0o700, dir_fd=root_fd)
            except FileExistsError:
                created = False
                try:
                    metadata = os.stat(RESERVED_SCRATCH, dir_fd=root_fd, follow_symlinks=False)
                except OSError:
                    return err("IO_FAILURE")
                import stat

                if not stat.S_ISDIR(metadata.st_mode):
                    return err("UNSAFE_PATH")
            marker_fd = os.open(RESERVED_SCRATCH, _DICT_FLAGS, dir_fd=root_fd)
            try:
                payload = json.dumps(
                    {"transaction_id": manifest.transaction_id, "state_root_id": manifest.state_root_id},
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("ascii")
                existing = self._read_marker(marker_fd)
                if isinstance(existing, Err):
                    return existing
                if existing.value is not None:
                    if existing.value != payload:
                        return err("DESTINATION_CONFLICT")
                    return ok(None)
                if not created:
                    return err("RECOVERY_REQUIRED")
                written = write_noreplace(marker_fd, "marker", payload)
                if isinstance(written, Err):
                    return written
                return fsync_directory(marker_fd)
            finally:
                os.close(marker_fd)
        finally:
            os.close(root_fd)

    def _read_marker(self, marker_fd: int) -> Result[bytes | None]:
        try:
            descriptor = os.open("marker", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=marker_fd)
        except FileNotFoundError:
            return ok(None)
        except OSError:
            return err("UNSAFE_PATH")
        try:
            return ok(os.read(descriptor, MAX_TXN_RECORD_BYTES))
        except OSError:
            return err("IO_FAILURE")
        finally:
            os.close(descriptor)

    def append_event(self, transaction_id: str, sequence: int, event: TxnEvent) -> Result[None]:
        if event.sequence != sequence:
            return err("INVALID_ARGUMENT")
        if sequence >= MAX_TXN_EVENTS:
            return err("REVIEW_LIMIT")
        key = _event_key(transaction_id, sequence)
        existing = self._store.read_json(key, MAX_TXN_RECORD_BYTES)
        if isinstance(existing, Err):
            return existing
        if existing.value is not None:
            if existing.value == _event_payload(event):
                return ok(None)
            return err("IO_FAILURE")
        return self._store.write_json(key, _event_payload(event), max_bytes=MAX_TXN_RECORD_BYTES)

    def stage_preimage(self, transaction_id: str, ordinal: int, content: bytes) -> Result[None]:
        return self._store.write_bytes(_preimage_key(transaction_id, ordinal), content)

    def stage_scratch_postimage(self, transaction_id: str, ordinal: int, content: bytes) -> Result[None]:
        try:
            root_fd = os.open(self._vault_root, _DICT_FLAGS)
        except OSError:
            return err("UNSAFE_PATH")
        try:
            scratch = open_subdirectory(root_fd, RESERVED_SCRATCH)
            if isinstance(scratch, Err):
                return scratch
            current = scratch.value
            try:
                for part in ("staging", transaction_id):
                    created = ensure_directory(current, part)
                    if isinstance(created, Err):
                        return created
                    opened = open_subdirectory(current, part)
                    if isinstance(opened, Err):
                        return opened
                    os.close(current)
                    current = opened.value
                written = write_noreplace(current, f"{ordinal:08d}", content)
                if isinstance(written, Err):
                    return written
                return fsync_directory(current)
            finally:
                os.close(current)
        finally:
            os.close(root_fd)

    def read_scratch_postimage(self, transaction_id: str, ordinal: int, limit: int) -> Result[bytes | None]:
        try:
            root_fd = os.open(self._vault_root, _DICT_FLAGS)
        except OSError:
            return err("UNSAFE_PATH")
        try:
            scratch = open_subdirectory(root_fd, RESERVED_SCRATCH)
            if isinstance(scratch, Err):
                return ok(None) if scratch.error.code == "NOT_FOUND" else scratch
            current = scratch.value
            try:
                for part in ("staging", transaction_id):
                    opened = open_subdirectory(current, part)
                    if isinstance(opened, Err):
                        return ok(None) if opened.error.code == "NOT_FOUND" else opened
                    os.close(current)
                    current = opened.value
                return read_at(current, f"{ordinal:08d}", limit=limit)
            finally:
                os.close(current)
        finally:
            os.close(root_fd)

    def stage_postimage(self, transaction_id: str, ordinal: int, content: bytes) -> Result[None]:
        return self._store.write_bytes(_postimage_key(transaction_id, ordinal), content)

    def read_preimage(self, transaction_id: str, ordinal: int, limit: int) -> Result[bytes | None]:
        return self._store.read_bytes(_preimage_key(transaction_id, ordinal), limit)

    def read_postimage(self, transaction_id: str, ordinal: int, limit: int) -> Result[bytes | None]:
        return self._store.read_bytes(_postimage_key(transaction_id, ordinal), limit)

    def read_verified_journal(self, transaction_id: str) -> Result[TxnStateView]:
        manifest_payload = self._store.read_json(_manifest_key(transaction_id), MAX_TXN_RECORD_BYTES)
        if isinstance(manifest_payload, Err):
            return manifest_payload
        if manifest_payload.value is None:
            return err("NOT_FOUND")
        manifest = _manifest_from_payload(manifest_payload.value)
        if isinstance(manifest, Err):
            return manifest
        raw_keys = self._store.list_keys(CacheKey(f"transactions/{transaction_id}/events"))
        if isinstance(raw_keys, Err):
            return raw_keys
        events: list[TxnEvent] = []
        for key in raw_keys.value:
            name = str(key).rsplit("/", 1)[-1]
            if not name.isdigit():
                return err("IO_FAILURE")
            payload = self._store.read_json(key, MAX_TXN_RECORD_BYTES)
            if isinstance(payload, Err):
                return payload
            if payload.value is None:
                return err("IO_FAILURE")
            event = _event_from_payload(payload.value)
            if isinstance(event, Err):
                return event
            events.append(event.value)
        events.sort(key=lambda item: item.sequence)
        if [event.sequence for event in events] != list(range(len(events))):
            return err("IO_FAILURE")
        return ok(
            TxnStateView(
                manifest=manifest.value,
                events=tuple(events),
                state=state_from_events(tuple(events)),
                committed=state_from_events(tuple(events)) == "COMMITTED",
            )
        )


__all__ = ["MAX_TXN_EVENTS", "MAX_TXN_RECORD_BYTES", "ApplyJournal"]
