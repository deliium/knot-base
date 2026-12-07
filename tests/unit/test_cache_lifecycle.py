from __future__ import annotations

from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore
from knot_base.application.maintenance import prune_structural_cache
from knot_base.domain.identity import CacheKey, VaultFingerprint
from knot_base.domain.results import Ok


def test_prune_keeps_referenced_keys_and_leaves_other_prefixes(tmp_path: Path) -> None:
    store = DerivedStore(tmp_path / "cache")
    vault = VaultFingerprint("a" * 64)
    keep = CacheKey(f"structural/{vault.value}/keep/tree")
    drop = CacheKey(f"structural/{vault.value}/drop/tree")
    draft = CacheKey("drafts/x")
    for key in (keep, drop, draft):
        assert isinstance(store.write_json(key, {"ok": True}, max_bytes=1024), Ok)
    result = prune_structural_cache(store, vault, (keep,))
    assert isinstance(result, Ok)
    assert result.value.deleted == 1
    assert isinstance(store.read_json(keep, 1024), Ok)
    assert store.read_json(keep, 1024).value is not None
    assert store.read_json(drop, 1024).value is None
    assert store.read_json(draft, 1024).value is not None


def test_prune_is_idempotent(tmp_path: Path) -> None:
    store = DerivedStore(tmp_path / "cache")
    vault = VaultFingerprint("b" * 64)
    assert isinstance(store.write_json(CacheKey(f"structural/{vault.value}/x/tree"), {}, max_bytes=1024), Ok)
    first = prune_structural_cache(store, vault, ())
    second = prune_structural_cache(store, vault, ())
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert first.value.deleted == 1
    assert second.value.deleted == 0


def test_delete_key_is_prefix_safe_by_construction(tmp_path: Path) -> None:
    store = DerivedStore(tmp_path / "cache")
    assert isinstance(store.write_json(CacheKey("structural/x/tree"), {}, max_bytes=1024), Ok)
    result = store.delete_key(CacheKey("structural/x/tree"))
    assert isinstance(result, Ok)
    assert store.read_json(CacheKey("structural/x/tree"), 1024).value is None


def test_load_checkpoint_discards_corrupt_and_mismatched_records(tmp_path: Path) -> None:
    from knot_base.application.maintenance import checkpoint_key, load_checkpoint
    from knot_base.domain.diagnostics import DiagnosticBag

    store = DerivedStore(tmp_path / "cache")
    vault = VaultFingerprint("c" * 64)
    key = checkpoint_key(vault, "d" * 64)
    assert isinstance(store.write_bytes(key, b"{not json"), Ok)
    bag = DiagnosticBag()
    loaded = load_checkpoint(store, vault, "d" * 64, bag=bag)
    assert isinstance(loaded, Ok) and loaded.value is None
    assert [item.code for item in bag.items()] == ["cache_corrupt"]

    payload = {
        "schema_version": 1,
        "vault_fingerprint": "e" * 64,
        "inventory_digest": "d" * 64,
        "parser_version": "obsidian-md-v1",
        "rules_digest": "inventory-rules-v1",
        "completed": [],
        "failed": [],
    }
    assert isinstance(store.write_json(key, payload, max_bytes=1024), Ok)
    bag = DiagnosticBag()
    mismatched = load_checkpoint(store, vault, "d" * 64, bag=bag)
    assert isinstance(mismatched, Ok) and mismatched.value is None
    assert [item.code for item in bag.items()] == ["checkpoint_discarded"]


def test_prune_reports_size_against_limit(tmp_path: Path) -> None:
    from knot_base.application.maintenance import prune_structural_cache

    store = DerivedStore(tmp_path / "cache")
    vault = VaultFingerprint("f" * 64)
    for index in range(3):
        assert isinstance(
            store.write_json(CacheKey(f"structural/{vault.value}/{index}/tree"), {"x": "y" * 100}, max_bytes=1024),
            Ok,
        )
    result = prune_structural_cache(store, vault, ())
    assert isinstance(result, Ok)
    assert result.value.deleted == 3
    assert result.value.bytes_freed > 0
    assert result.value.over_limit is False
