"""Derived structural cache lifecycle and recovery."""

from __future__ import annotations

from knot_base.domain.checkpoint import ScanCheckpoint, checkpoint_from_payload
from knot_base.domain.diagnostics import Diagnostic, DiagnosticBag
from knot_base.domain.identity import CacheKey, VaultFingerprint
from knot_base.domain.limits import MAX_MANIFEST_JSON_BYTES, MAX_STRUCTURAL_CACHE_BYTES
from knot_base.domain.manifest import PruneResult
from knot_base.domain.results import Ok, Result, ok
from knot_base.ports import DerivedArtifactStore


def checkpoint_key(vault: VaultFingerprint, inventory_digest: str) -> CacheKey:
    return CacheKey(f"checkpoints/{vault.value}/{inventory_digest}/scan")


def load_checkpoint(
    store: DerivedArtifactStore,
    vault: VaultFingerprint,
    inventory_digest: str,
    *,
    bag: DiagnosticBag | None = None,
) -> Result[ScanCheckpoint | None]:
    read = store.read_json(checkpoint_key(vault, inventory_digest), MAX_MANIFEST_JSON_BYTES)
    if not isinstance(read, Ok):
        if bag is not None:
            bag.add(Diagnostic("cache_corrupt", "warning", subject_ref=read.error.code))
        return ok(None)
    if read.value is None:
        return ok(None)
    try:
        checkpoint = checkpoint_from_payload(read.value)
    except (ValueError, KeyError, TypeError):
        if bag is not None:
            bag.add(Diagnostic("checkpoint_discarded", "warning"))
        return ok(None)
    if checkpoint.vault_fingerprint != vault.value or checkpoint.inventory_digest != inventory_digest:
        if bag is not None:
            bag.add(Diagnostic("checkpoint_discarded", "warning"))
        return ok(None)
    return ok(checkpoint)


def _cache_bytes(store: DerivedArtifactStore, keys: tuple[CacheKey, ...]) -> int:
    total = 0
    for key in keys:
        payload = store.read_bytes(key, MAX_MANIFEST_JSON_BYTES)
        if isinstance(payload, Ok) and payload.value is not None:
            total += len(payload.value)
    return total


def prune_structural_cache(
    store: DerivedArtifactStore,
    vault: VaultFingerprint,
    keep_keys: tuple[CacheKey, ...],
) -> Result[PruneResult]:
    prefix = CacheKey(f"structural/{vault.value}")
    before = store.list_keys(prefix)
    if not isinstance(before, Ok):
        return before
    before_bytes = _cache_bytes(store, before.value)
    pruned = store.prune(prefix, keep_keys)
    if not isinstance(pruned, Ok):
        return pruned
    after = store.list_keys(prefix)
    after_bytes = _cache_bytes(store, after.value) if isinstance(after, Ok) else before_bytes
    return ok(
        PruneResult(
            deleted=len(pruned.value),
            kept=len(keep_keys),
            bytes_freed=max(0, before_bytes - after_bytes),
            over_limit=after_bytes > MAX_STRUCTURAL_CACHE_BYTES,
        )
    )
