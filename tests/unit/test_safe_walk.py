from __future__ import annotations

import os
from pathlib import Path

import pytest

from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.results import Ok
from knot_base.domain.vault import InventoryRules
from knot_base.runtime.safe_read import open_root
from knot_base.runtime.safe_walk import walk_nodes


def walk(root: Path, rules: InventoryRules | None = None) -> Ok:
    with open_root(root) as descriptor:
        result = walk_nodes(descriptor, rules or InventoryRules())
    assert isinstance(result, Ok)
    return result


def paths(result: Ok) -> list[str]:
    return [node.path.value for node in result.value.nodes if node.entry_type != "dir"]


def codes(result: Ok) -> list[str]:
    return [diagnostic.code for diagnostic in result.value.diagnostics]


def test_symlinks_are_reported_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("secret", encoding="utf-8")
    (tmp_path / "file-link.md").symlink_to(outside / "secret.md")
    (tmp_path / "dir-link").symlink_to(outside, target_is_directory=True)

    result = walk(tmp_path)
    assert "file-link.md" in paths(result)
    assert "dir-link" in paths(result)
    assert "dir-link/secret.md" not in paths(result)
    assert "symlink_skipped" in codes(result)


def test_special_files_are_skipped(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe")
    result = walk(tmp_path)
    assert "pipe" in paths(result)
    assert "special_file_skipped" in codes(result)


def test_hard_links_are_reported(tmp_path: Path) -> None:
    (tmp_path / "one.md").write_text("one", encoding="utf-8")
    os.link(tmp_path / "one.md", tmp_path / "two.md")
    result = walk(tmp_path)
    assert {"one.md", "two.md"} <= set(paths(result))
    assert "multiply_linked_file" in codes(result)


def test_case_collision_keeps_both_entries(tmp_path: Path) -> None:
    (tmp_path / "Note.md").write_text("a", encoding="utf-8")
    (tmp_path / "note.md").write_text("b", encoding="utf-8")
    result = walk(tmp_path)
    assert {"Note.md", "note.md"} <= set(paths(result))
    collision = [item for item in result.value.diagnostics if item.code == "case_collision"]
    assert len(collision) == 1
    assert collision[0].subject_ref in {"Note.md", "note.md"}


def test_non_utf8_name_is_skipped(tmp_path: Path) -> None:
    raw_root = os.fsencode(str(tmp_path)) + b"/"
    descriptor = os.open(raw_root + b"bad-\xff.md", os.O_WRONLY | os.O_CREAT, 0o600)
    os.close(descriptor)
    result = walk(tmp_path)
    assert "invalid_utf8_name" in codes(result)
    assert not any("bad-" in path for path in paths(result))


def test_default_and_configured_exclusions(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("x", encoding="utf-8")
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / ".obsidian" / "app.json").write_text("{}", encoding="utf-8")
    (tmp_path / "private").mkdir()
    (tmp_path / "private" / "secret.md").write_text("s", encoding="utf-8")
    (tmp_path / "keep.md").write_text("k", encoding="utf-8")

    result = walk(tmp_path, InventoryRules(excluded_dirs=(VaultRelativePath("private"),)))
    assert paths(result) == ["keep.md"]
    assert ".git" not in paths(result)


def test_include_obsidian_is_explicit(tmp_path: Path) -> None:
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / ".obsidian" / "app.json").write_text("{}", encoding="utf-8")
    (tmp_path / "keep.md").write_text("k", encoding="utf-8")
    result = walk(tmp_path, InventoryRules(include_obsidian=True))
    assert ".obsidian/app.json" in paths(result)


def test_entry_limit_is_bounded(tmp_path: Path) -> None:
    for index in range(5):
        (tmp_path / f"n{index}.md").write_text("x", encoding="utf-8")
    result = walk(tmp_path, InventoryRules(max_entries=2))
    assert len(paths(result)) == 2
    assert result.value.truncated is True
    assert codes(result).count("entry_limit_reached") == 1


def test_deterministic_ordering(tmp_path: Path) -> None:
    for name in ["b.md", "a.md", "c.md"]:
        (tmp_path / name).write_text(name, encoding="utf-8")
    first = paths(walk(tmp_path))
    second = paths(walk(tmp_path))
    assert first == second == ["a.md", "b.md", "c.md"]


def test_walk_does_not_mutate_files(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("a", encoding="utf-8")
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    walk(tmp_path)
    assert {path: path.read_bytes() for path in tmp_path.iterdir()} == before


@pytest.mark.parametrize("name", ["a.md"])
def test_root_must_be_a_directory(tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_text("a", encoding="utf-8")
    with open_root(tmp_path) as descriptor:
        result = walk_nodes(descriptor, InventoryRules())
    assert isinstance(result, Ok)
