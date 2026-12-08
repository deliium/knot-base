"""Descriptor-relative, no-follow vault enumeration.

The walker never resolves paths, follows symlinks, reads special files or writes
anything. Unsafe entries stay visible as nodes with diagnostics so callers can report
them instead of silently dropping them.
"""

from __future__ import annotations

import contextlib
import os
import stat
from dataclasses import dataclass
from typing import Literal

from knot_base.domain.diagnostics import Diagnostic, DiagnosticBag
from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.limits import MAX_WALK_DEPTH
from knot_base.domain.results import Result, err, ok
from knot_base.domain.vault import InventoryRules

DEFAULT_EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".obsidian",
        ".trash",
        "node_modules",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".hypothesis",
        "build",
        "dist",
        ".idea",
        ".vscode",
    }
)
DEFAULT_EXCLUDED_FILES = frozenset({".DS_Store"})
RESERVED_SCRATCH = ".kb-txn"

EntryType = Literal["dir", "file", "symlink", "special"]
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


@dataclass(frozen=True, slots=True)
class WalkedNode:
    path: VaultRelativePath
    entry_type: EntryType
    size: int
    link_count: int
    device: int
    inode: int

    def __post_init__(self) -> None:
        if self.entry_type not in {"dir", "file", "symlink", "special"}:
            raise ValueError("unknown walked node type")
        if self.size < 0:
            raise ValueError("walked node size must be nonnegative")
        if self.link_count < 1:
            raise ValueError("walked node link count must be at least one")


@dataclass(frozen=True, slots=True)
class WalkResult:
    nodes: tuple[WalkedNode, ...]
    diagnostics: tuple[Diagnostic, ...]
    truncated: bool


def _excluded_relative(relative: str, rules: InventoryRules) -> bool:
    for excluded in rules.excluded_dirs:
        value = excluded.value
        if relative == value or relative.startswith(value + "/"):
            return True
    return False


def _dir_excluded(name: str, relative: str, rules: InventoryRules) -> bool:
    if name == ".git":
        return True
    if name == ".obsidian" and not rules.include_obsidian:
        return True
    if name in DEFAULT_EXCLUDED_DIRS and not (name == ".obsidian" and rules.include_obsidian):
        return True
    return _excluded_relative(relative, rules)


def walk_nodes(root_fd: int, rules: InventoryRules) -> Result[WalkResult]:
    try:
        root_metadata = os.fstat(root_fd)
    except OSError:
        return err("IO_FAILURE")
    if not stat.S_ISDIR(root_metadata.st_mode):
        return err("UNSAFE_PATH")

    nodes: list[WalkedNode] = []
    bag = DiagnosticBag()
    truncated = False
    case_seen: dict[str, VaultRelativePath] = {}
    limit_reported = False

    stack: list[tuple[int, tuple[str, ...], int]] = [(os.dup(root_fd), (), 0)]
    try:
        while stack:
            directory_fd, prefix, depth = stack.pop()
            child_frames: list[tuple[int, tuple[str, ...], int]] = []
            try:
                entries = sorted(os.scandir(directory_fd), key=lambda item: item.name)
            except OSError:
                bag.add(Diagnostic("unreadable_file", "warning"))
                truncated = True
                _close(directory_fd)
                continue

            for entry in entries:
                if len(nodes) >= rules.max_entries:
                    truncated = True
                    if not limit_reported:
                        bag.add(Diagnostic("entry_limit_reached", "warning"))
                        limit_reported = True
                    break

                name = entry.name
                try:
                    name.encode("utf-8")
                except UnicodeEncodeError:
                    bag.add(Diagnostic("invalid_utf8_name", "warning"))
                    truncated = True
                    continue

                if not prefix and name == RESERVED_SCRATCH:
                    if entry.is_dir(follow_symlinks=False):
                        continue
                    bag.add(
                        Diagnostic(
                            "reserved_name_conflict",
                            "error",
                            path=VaultRelativePath(RESERVED_SCRATCH),
                        )
                    )
                if entry.is_dir(follow_symlinks=False) and _dir_excluded(name, "/".join((*prefix, name)), rules):
                    continue
                if entry.is_file(follow_symlinks=False) and name in DEFAULT_EXCLUDED_FILES:
                    continue

                relative = "/".join((*prefix, name))
                try:
                    path = VaultRelativePath(relative)
                except ValueError:
                    bag.add(Diagnostic("unreadable_file", "warning"))
                    truncated = True
                    continue

                try:
                    metadata = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
                except OSError:
                    bag.add(Diagnostic("unreadable_file", "warning", path=path))
                    truncated = True
                    continue

                folded = path.value.casefold()
                previous = case_seen.get(folded)
                if previous is not None:
                    bag.add(Diagnostic("case_collision", "warning", path=path, subject_ref=previous.value))
                else:
                    case_seen[folded] = path

                if stat.S_ISLNK(metadata.st_mode):
                    nodes.append(
                        WalkedNode(
                            path,
                            "symlink",
                            max(0, metadata.st_size),
                            metadata.st_nlink,
                            metadata.st_dev,
                            metadata.st_ino,
                        )
                    )
                    bag.add(Diagnostic("symlink_skipped", "warning", path=path))
                    continue
                if stat.S_ISDIR(metadata.st_mode):
                    nodes.append(
                        WalkedNode(path, "dir", 0, max(1, metadata.st_nlink), metadata.st_dev, metadata.st_ino)
                    )
                    child_depth = depth + 1
                    if child_depth >= rules.max_depth:
                        bag.add(Diagnostic("parse_limit_reached", "warning", path=path))
                        truncated = True
                        continue
                    try:
                        child_fd = os.open(name, _DIR_FLAGS, dir_fd=directory_fd)
                    except OSError:
                        bag.add(Diagnostic("unreadable_file", "warning", path=path))
                        truncated = True
                        continue
                    child_frames.append((child_fd, (*prefix, name), child_depth))
                    continue
                if stat.S_ISREG(metadata.st_mode):
                    nodes.append(
                        WalkedNode(
                            path,
                            "file",
                            metadata.st_size,
                            metadata.st_nlink,
                            metadata.st_dev,
                            metadata.st_ino,
                        )
                    )
                    if metadata.st_nlink != 1:
                        bag.add(Diagnostic("multiply_linked_file", "warning", path=path))
                    if metadata.st_dev != root_metadata.st_dev:
                        bag.add(Diagnostic("cross_device_file", "warning", path=path))
                    continue

                nodes.append(
                    WalkedNode(
                        path,
                        "special",
                        max(0, metadata.st_size),
                        max(1, metadata.st_nlink),
                        metadata.st_dev,
                        metadata.st_ino,
                    )
                )
                bag.add(Diagnostic("special_file_skipped", "warning", path=path))

            _close(directory_fd)
            stack.extend(reversed(child_frames))
            if truncated and len(nodes) >= rules.max_entries:
                for frame_fd, _, _ in stack:
                    _close(frame_fd)
                stack.clear()
    finally:
        for frame_fd, _, _ in stack:
            _close(frame_fd)

    return ok(
        WalkResult(
            nodes=tuple(nodes),
            diagnostics=bag.items(),
            truncated=truncated or bag.truncated,
        )
    )


def _close(descriptor: int) -> None:
    with contextlib.suppress(OSError):
        os.close(descriptor)


__all__ = [
    "DEFAULT_EXCLUDED_DIRS",
    "DEFAULT_EXCLUDED_FILES",
    "MAX_WALK_DEPTH",
    "WalkResult",
    "WalkedNode",
    "walk_nodes",
]
