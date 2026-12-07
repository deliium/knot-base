from __future__ import annotations

import hashlib
import os
import socket
from pathlib import Path
from unittest import mock

import pytest
from hypothesis import given
from hypothesis import strategies as st

from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.results import Err, Ok
from knot_base.runtime.safe_read import hash_regular, open_root, read_regular, read_selected_file


def read(root: Path, relative: str, limit: int = 4096, **kwargs: object) -> Ok[bytes] | Err:
    with open_root(root) as descriptor:
        return read_regular(descriptor, VaultRelativePath(relative), limit=limit, **kwargs)  # type: ignore[arg-type]


def test_ordinary_file_round_trips(tmp_path: Path) -> None:
    (tmp_path / "note.md").write_bytes(b"# Hello\n")
    result = read(tmp_path, "note.md")
    assert isinstance(result, Ok)
    assert result.value == b"# Hello\n"


def test_exact_limit_passes_and_oversize_fails(tmp_path: Path) -> None:
    (tmp_path / "note.md").write_bytes(b"12345")
    assert isinstance(read(tmp_path, "note.md", limit=5), Ok)
    oversized = read(tmp_path, "note.md", limit=4)
    assert isinstance(oversized, Err)
    assert oversized.error.code == "INVALID_ARGUMENT"


def test_final_and_dangling_symlinks_are_rejected(tmp_path: Path) -> None:
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")
    (tmp_path / "link.md").symlink_to(tmp_path / "outside.txt")
    (tmp_path / "dangling.md").symlink_to(tmp_path / "missing.txt")
    for name in ("link.md", "dangling.md"):
        result = read(tmp_path, name)
        assert isinstance(result, Err)
        assert result.error.code == "UNSAFE_PATH"


def test_ancestor_symlink_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "note.md").write_text("outside", encoding="utf-8")
    (tmp_path / "sub").symlink_to(outside, target_is_directory=True)
    result = read(tmp_path, "sub/note.md")
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"


def test_hard_link_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "note.md").write_text("one", encoding="utf-8")
    os.link(tmp_path / "note.md", tmp_path / "second.md")
    result = read(tmp_path, "note.md")
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"


def test_fifo_and_socket_are_rejected(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe")
    result = read(tmp_path, "pipe")
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.bind(str(tmp_path / "sock"))
        result = read(tmp_path, "sock")
        assert isinstance(result, Err)
        assert result.error.code == "UNSAFE_PATH"
    finally:
        sock.close()


def test_character_device_is_rejected() -> None:
    with open_root(Path("/dev")) as descriptor:
        result = read_regular(descriptor, VaultRelativePath("null"), limit=10)
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"


def test_name_swap_after_pin_does_not_redirect(tmp_path: Path) -> None:
    target = tmp_path / "note.md"
    target.write_bytes(b"original")
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"outside")

    def swap() -> None:
        target.rename(tmp_path / "moved.md")
        target.symlink_to(outside)

    result = read(tmp_path, "note.md", _after_pin=swap)
    assert isinstance(result, Ok)
    assert result.value == b"original"
    assert outside.read_bytes() == b"outside"


def test_in_place_change_after_pin_fails_closed(tmp_path: Path) -> None:
    target = tmp_path / "note.md"
    target.write_bytes(b"original")

    def mutate() -> None:
        target.write_bytes(b"changed bytes")

    result = read(tmp_path, "note.md", _after_pin=mutate)
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"


def test_missing_procfs_fails_closed(tmp_path: Path) -> None:
    (tmp_path / "note.md").write_bytes(b"data")
    real_open = os.open

    def guarded_open(path: str | bytes, *args: object, **kwargs: object) -> int:
        if str(path).startswith("/proc/self/fd/"):
            raise FileNotFoundError(path)
        return real_open(path, *args, **kwargs)  # type: ignore[arg-type]

    with mock.patch("knot_base.runtime.safe_read.os.open", side_effect=guarded_open):
        result = read(tmp_path, "note.md")
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"


def test_descriptors_are_closed(tmp_path: Path) -> None:
    (tmp_path / "note.md").write_bytes(b"data")
    before = len(list(Path("/proc/self/fd").iterdir()))
    read(tmp_path, "note.md")
    after = len(list(Path("/proc/self/fd").iterdir()))
    assert after == before


@given(st.text(min_size=0, max_size=40))
def test_path_constructor_property(segment: str) -> None:
    raw = f"dir/{segment}.md"
    try:
        parsed = VaultRelativePath.parse(raw)
    except ValueError:
        return
    assert "\\" not in parsed.value
    assert "\x00" not in parsed.value
    assert ".." not in parsed.parts
    assert "." not in parsed.parts
    assert "" not in parsed.parts


@pytest.mark.parametrize(
    "raw",
    ["", "/absolute", "../up", "a/../b", "a//b", "a/./b", "a\\b", "a\x00b", ".git/config"],
)
def test_disallowed_paths_are_rejected(raw: str) -> None:
    with pytest.raises(ValueError):
        VaultRelativePath.parse(raw)


def test_outer_sentinel_is_unchanged(tmp_path: Path) -> None:
    root = tmp_path / "vault"
    root.mkdir()
    (root / "note.md").write_bytes(b"content")
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"sentinel")
    before = hashlib.sha256(outside.read_bytes()).hexdigest()
    read(root, "note.md")
    assert hashlib.sha256(outside.read_bytes()).hexdigest() == before


def test_hash_regular_matches_sha256(tmp_path: Path) -> None:
    payload = b"# hash me\n" * 1000
    (tmp_path / "note.md").write_bytes(payload)
    with open_root(tmp_path) as descriptor:
        result = hash_regular(descriptor, VaultRelativePath("note.md"), limit=len(payload))
    assert isinstance(result, Ok)
    assert result.value.value == hashlib.sha256(payload).hexdigest()


def test_hash_regular_respects_limit(tmp_path: Path) -> None:
    (tmp_path / "note.md").write_bytes(b"12345")
    with open_root(tmp_path) as descriptor:
        result = hash_regular(descriptor, VaultRelativePath("note.md"), limit=4)
    assert isinstance(result, Err)
    assert result.error.code == "INVALID_ARGUMENT"


def test_hash_regular_rejects_symlink_and_hardlink(tmp_path: Path) -> None:
    (tmp_path / "target.md").write_text("x", encoding="utf-8")
    (tmp_path / "link.md").symlink_to(tmp_path / "target.md")
    os.link(tmp_path / "target.md", tmp_path / "second.md")
    with open_root(tmp_path) as descriptor:
        symlink = hash_regular(descriptor, VaultRelativePath("link.md"), limit=100)
        hardlink = hash_regular(descriptor, VaultRelativePath("target.md"), limit=100)
    assert isinstance(symlink, Err) and symlink.error.code == "UNSAFE_PATH"
    assert isinstance(hardlink, Err) and hardlink.error.code == "UNSAFE_PATH"


def test_hash_regular_detects_change_after_pin(tmp_path: Path) -> None:
    target = tmp_path / "note.md"
    target.write_bytes(b"original")

    def mutate() -> None:
        target.write_bytes(b"changed bytes")

    with open_root(tmp_path) as descriptor:
        result = hash_regular(descriptor, VaultRelativePath("note.md"), limit=100, _after_pin=mutate)
    assert isinstance(result, Err)
    assert result.error.code == "UNSAFE_PATH"


def test_read_selected_file_round_trips_and_rejects_unsafe(tmp_path: Path) -> None:
    target = tmp_path / "source.md"
    target.write_bytes(b"hello")
    result = read_selected_file(target, limit=10)
    assert isinstance(result, Ok)
    assert result.value == b"hello"

    relative = read_selected_file(Path("source.md"), limit=10)
    assert isinstance(relative, Err) and relative.error.code == "INVALID_ARGUMENT"

    link = tmp_path / "link.md"
    link.symlink_to(target)
    unsafe = read_selected_file(link, limit=10)
    assert isinstance(unsafe, Err) and unsafe.error.code == "UNSAFE_PATH"
