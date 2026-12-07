from __future__ import annotations

import json
from pathlib import Path

from tests.compiler_support import snapshot_for

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader
from knot_base.application.compiler_cache import CompilerCache, stage_key
from knot_base.domain.identity import CacheKey, NoteId
from knot_base.domain.results import Err, Ok


def cache(tmp_path: Path) -> tuple[CompilerCache, DerivedStore]:
    store = DerivedStore(tmp_path / "data")
    return CompilerCache(store, DerivedStoreReader(tmp_path / "data")), store


def test_checkpoint_round_trip_and_corruption_is_a_miss(tmp_path: Path) -> None:
    value, _store = cache(tmp_path)
    snapshot = snapshot_for()
    key = stage_key(snapshot, "freeze", extra={"mode": "continue"})
    stored = value.store_checkpoint(key, "freeze", snapshot.key, {"count": 2, "ok": True})
    assert isinstance(stored, Ok), stored
    loaded = value.load_checkpoint(key)
    assert isinstance(loaded, Ok) and loaded.value is not None
    assert loaded.value.payload == {"count": 2, "ok": True}
    payload = {
        "schema_version": 1,
        "stage": "freeze",
        "snapshot_key": str(snapshot.key),
        "digest": key.value,
        "payload": {"count": 3},
    }
    _store.write_json(CacheKey(f"compiler/stage/{key.value}"), payload, max_bytes=1024)
    corrupted = value.load_checkpoint(key)
    assert isinstance(corrupted, Ok) and corrupted.value is None


def test_blob_writes_are_content_addressed_and_idempotent(tmp_path: Path) -> None:
    value, _store = cache(tmp_path)
    first = value.write_blob(b"exact bytes")
    second = value.write_blob(b"exact bytes")
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert first.value == second.value
    assert value.read_blob(first.value).value == b"exact bytes"  # type: ignore[union-attr]
    key = CacheKey(f"compiler/blob/{first.value.content_hash.value}")
    _store.write_bytes(key, b"different")
    broken = value.read_blob(first.value)
    assert isinstance(broken, Err)


def test_uuid_allocation_is_stable_and_locked(tmp_path: Path) -> None:
    value, _store = cache(tmp_path)
    counter = 0

    def factory() -> NoteId:
        nonlocal counter
        counter += 1
        return NoteId.parse(f"00000000-0000-4000-8000-{counter:012d}")

    first = value.allocate_note_id(checkout="a" * 64, subject_ref="subject", slot="concept-x", factory=factory)
    second = value.allocate_note_id(checkout="a" * 64, subject_ref="subject", slot="concept-x", factory=factory)
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert first.value == second.value
    assert counter == 1


def test_read_only_cache_never_creates_or_writes(tmp_path: Path) -> None:
    root = tmp_path / "absent"
    value = CompilerCache(None, DerivedStoreReader(root))
    key = stage_key(snapshot_for(), "freeze")
    assert isinstance(value.load_checkpoint(key), Ok)
    assert isinstance(value.store_checkpoint(key, "freeze", snapshot_for().key, {}), Err)
    assert isinstance(value.write_blob(b"x"), Err)
    assert not root.exists()


def test_stage_key_is_segmented_and_deterministic(tmp_path: Path) -> None:
    del tmp_path
    snapshot = snapshot_for()
    first = stage_key(snapshot, "render", element_ordinals=(0, 1))
    second = stage_key(snapshot, "render", element_ordinals=(0, 1))
    whole = stage_key(snapshot, "render")
    assert first == second
    assert first != whole
    assert first != stage_key(snapshot, "decisions", element_ordinals=(0, 1))


def test_checkpoint_rejects_secret_like_payloads(tmp_path: Path) -> None:
    value, _store = cache(tmp_path)
    snapshot = snapshot_for()
    key = stage_key(snapshot, "inference")
    stored = value.store_checkpoint(key, "inference", snapshot.key, {"prompt": "secret"})
    assert isinstance(stored, Err)
    assert json.dumps({"prompt": "secret"})
