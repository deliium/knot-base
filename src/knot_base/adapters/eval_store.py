"""Private, atomic publication and verified reading of evaluation runs."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader, validate_cache_key
from knot_base.domain.eval_receipt import RunReceiptV1, decode_receipt
from knot_base.domain.evaluation import sha256_hex
from knot_base.domain.identity import CacheKey
from knot_base.domain.results import Err, Result, err, ok

_SCHEMA_VERSION = 1
_RUN_PREFIX = "eval/runs"


def _key(run_id: str, name: str) -> CacheKey:
    value = f"{_RUN_PREFIX}/{run_id}/{name}"
    if not validate_cache_key(CacheKey(value)):
        raise ValueError("invalid evaluation key")
    return CacheKey(value)


@dataclass(frozen=True, slots=True)
class StoredRun:
    run_id: str
    receipt: RunReceiptV1
    receipt_bytes: bytes
    report_markdown: bytes
    traces: bytes
    judgments: bytes


def new_run_id() -> str:
    return str(uuid.uuid4())


def publish_run(
    data_root: Path,
    run_id: str,
    *,
    receipt: bytes,
    report: bytes,
    traces: bytes,
    judgments: bytes,
) -> Result[StoredRun]:
    try:
        store = DerivedStore(data_root)
    except (ValueError, OSError):
        return err("UNSAFE_PATH")
    payloads = {"run": receipt, "report": report, "traces": traces, "judgments": judgments}
    try:
        with store.advisory_lock(_key(run_id, "lock")):
            existing = store.read_bytes(_key(run_id, "manifest"), 1024 * 1024)
            if isinstance(existing, Err):
                return existing
            if existing.value is not None:
                return err("DESTINATION_CONFLICT")
            for name, payload in payloads.items():
                written = store.write_bytes(_key(run_id, name), payload)
                if isinstance(written, Err):
                    return written
            manifest = {
                "schema_version": _SCHEMA_VERSION,
                "files": {name: sha256_hex(payload) for name, payload in sorted(payloads.items())},
            }
            written = store.write_json(_key(run_id, "manifest"), manifest, max_bytes=1024 * 1024)
            if isinstance(written, Err):
                return written
    except (ValueError, OSError):
        return err("IO_FAILURE")
    return read_run(data_root, run_id)


def read_run(data_root: Path, run_id: str) -> Result[StoredRun]:
    reader = DerivedStoreReader(data_root)
    manifest = reader.read_json(_key(run_id, "manifest"), 1024 * 1024)
    if isinstance(manifest, Err):
        return manifest
    if manifest.value is None:
        return err("NOT_FOUND")
    files = manifest.value.get("files")
    if not isinstance(files, dict):
        return err("IO_FAILURE")
    payloads: dict[str, bytes] = {}
    for name in ("run", "report", "traces", "judgments"):
        hashed = files.get(name)
        if not isinstance(hashed, str):
            return err("IO_FAILURE")
        loaded = reader.read_bytes(_key(run_id, name), 512 * 1024 * 1024)
        if isinstance(loaded, Err):
            return loaded
        if loaded.value is None or sha256_hex(loaded.value) != hashed:
            return err("STALE_REVISION")
        payloads[name] = loaded.value
    try:
        decoded = json.loads(payloads["run"].decode("utf-8"))
        receipt = decode_receipt(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return err("INVALID_ARGUMENT")
    if receipt.run_id != run_id:
        return err("INVALID_ARGUMENT")
    for name in ("traces", "judgments"):
        expected = receipt.checksums.get(name)
        if expected is not None and sha256_hex(payloads[name]) != expected:
            return err("STALE_REVISION")
    return ok(
        StoredRun(
            run_id=run_id,
            receipt=receipt,
            receipt_bytes=payloads["run"],
            report_markdown=payloads["report"],
            traces=payloads["traces"],
            judgments=payloads["judgments"],
        )
    )


def list_runs(data_root: Path) -> Result[tuple[str, ...]]:
    try:
        store = DerivedStore(data_root)
    except (ValueError, OSError):
        return err("UNSAFE_PATH")
    keys = store.list_keys(CacheKey(_RUN_PREFIX))
    if isinstance(keys, Err):
        return keys
    run_ids = sorted(
        {
            str(key).split("/")[2]
            for key in keys.value
            if str(key).startswith(f"{_RUN_PREFIX}/")
            and str(key).endswith("/manifest")
            and len(str(key).split("/")) == 4
        }
    )
    return ok(tuple(run_ids))


__all__ = ["StoredRun", "list_runs", "new_run_id", "publish_run", "read_run"]
