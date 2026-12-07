from __future__ import annotations

import json
import stat
import threading
from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore
from knot_base.domain.identity import CacheKey
from knot_base.domain.results import Err, Ok


def store(tmp_path: Path) -> DerivedStore:
    return DerivedStore(tmp_path / "cache")


def test_json_round_trip_and_idempotent_overwrite(tmp_path: Path) -> None:
    value = store(tmp_path)
    key = CacheKey("structural/v1/note/tree")
    payload = {"a": 1, "b": [True, None]}
    assert isinstance(value.write_json(key, payload), Ok)
    first = value.read_json(key, 1024)
    assert isinstance(first, Ok) and first.value == payload
    assert isinstance(value.write_json(key, payload), Ok)
    assert isinstance(value.read_json(key, 1024), Ok)


def test_missing_key_returns_none(tmp_path: Path) -> None:
    result = store(tmp_path).read_json(CacheKey("structural/v1/note/tree"), 1024)
    assert isinstance(result, Ok)
    assert result.value is None


def test_invalid_keys_are_rejected(tmp_path: Path) -> None:
    value = store(tmp_path)
    for key in ("../x", "/absolute", "", ".", "A/Upper", "a//b", "a/../b", "a/" + "b" * 300, "a/b/c/d/e/f/g/h/i"):
        result = value.write_json(CacheKey(key), {}, max_bytes=1024)
        assert isinstance(result, Err)
        assert result.error.code == "INVALID_ARGUMENT"


def test_payload_over_limit_is_rejected(tmp_path: Path) -> None:
    value = store(tmp_path)
    result = value.write_json(CacheKey("a/b"), {"value": "x" * 100}, max_bytes=10)
    assert isinstance(result, Err)
    assert result.error.code == "INVALID_ARGUMENT"


def test_symlinked_ancestor_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    value = DerivedStore(root)
    result = value.write_json(CacheKey("link/tree"), {}, max_bytes=1024)
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"
    assert not (outside / "tree").exists()


def test_file_modes(tmp_path: Path) -> None:
    value = store(tmp_path)
    assert stat.S_IMODE((tmp_path / "cache").stat().st_mode) == 0o700
    assert isinstance(value.write_json(CacheKey("a/b"), {}, max_bytes=1024), Ok)
    file_mode = stat.S_IMODE((tmp_path / "cache" / "a" / "b").stat().st_mode)
    assert file_mode == 0o600
    directory_mode = stat.S_IMODE((tmp_path / "cache" / "a").stat().st_mode)
    assert directory_mode == 0o700


def test_corrupt_json_returns_io_failure(tmp_path: Path) -> None:
    value = store(tmp_path)
    target = tmp_path / "cache" / "a" / "b"
    target.parent.mkdir(mode=0o700)
    target.write_bytes(b"{not json")
    result = value.read_json(CacheKey("a/b"), 1024)
    assert isinstance(result, Err)
    assert result.error.code == "IO_FAILURE"


def test_bytes_round_trip_and_limit(tmp_path: Path) -> None:
    value = store(tmp_path)
    payload = b"hello"
    assert isinstance(value.write_bytes(CacheKey("sources/blob"), payload), Ok)
    read = value.read_bytes(CacheKey("sources/blob"), 10)
    assert isinstance(read, Ok) and read.value == payload
    oversize = value.read_bytes(CacheKey("sources/blob"), 3)
    assert isinstance(oversize, Err)
    assert oversize.error.code == "INVALID_ARGUMENT"


def test_concurrent_writers_leave_a_valid_file(tmp_path: Path) -> None:
    value = store(tmp_path)
    key = CacheKey("a/b")
    results: list[object] = []

    def writer(payload: dict[str, object]) -> None:
        results.append(value.write_json(key, payload, max_bytes=4096))

    threads = [threading.Thread(target=writer, args=({"value": index},)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    final = value.read_json(key, 4096)
    assert isinstance(final, Ok)
    assert final.value is not None
    assert json.dumps(final.value)


def test_list_keys_is_sorted_and_prefix_scoped(tmp_path: Path) -> None:
    value = store(tmp_path)
    for key in ("structural/a/tree", "structural/b/tree", "drafts/x"):
        assert isinstance(value.write_json(CacheKey(key), {"ok": True}, max_bytes=1024), Ok)
    listed = value.list_keys(CacheKey("structural"))
    assert isinstance(listed, Ok)
    assert listed.value == (CacheKey("structural/a/tree"), CacheKey("structural/b/tree"))
