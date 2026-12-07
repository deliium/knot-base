"""Read-only filesystem inventory adapter.

Composes the guarded walker, streaming hashes and the domain inventory contract. The
adapter never receives a write capability and never mutates the vault.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from knot_base.domain.diagnostics import Diagnostic, DiagnosticBag, DiagnosticCode
from knot_base.domain.identity import ContentHash, VaultRelativePath
from knot_base.domain.limits import MAX_NOTE_BYTES
from knot_base.domain.results import Ok, Result, err, ok
from knot_base.domain.vault import (
    INVENTORY_SCHEMA_VERSION,
    InventoryEntry,
    InventoryEntryKind,
    InventoryRules,
    VaultInventory,
    is_markdown,
    media_type_for,
)
from knot_base.runtime.paths import identify_vault
from knot_base.runtime.safe_read import hash_regular, open_root
from knot_base.runtime.safe_walk import WalkedNode, walk_nodes

Reserve = Callable[[int], bool]


def _kind_for(path: VaultRelativePath, include_obsidian: bool) -> InventoryEntryKind:
    value = path.value
    if value.startswith(".knowledge/originals/"):
        return "original"
    if value.startswith(".knowledge/"):
        return "metadata"
    if include_obsidian and value.startswith(".obsidian/"):
        return "metadata"
    if is_markdown(path):
        return "note"
    return "attachment"


class FileSystemVaultInventoryProvider:
    """Deterministic, read-only vault inventory provider."""

    def scan(self, root: Path, rules: InventoryRules) -> Result[VaultInventory]:
        identity = identify_vault(root)
        if not isinstance(identity, Ok):
            return identity
        vault = identity.value
        with open_root(vault.root) as root_fd:
            return self.scan_fd(root_fd, rules)

    def scan_fd(
        self,
        root_fd: int,
        rules: InventoryRules,
        *,
        hash_paths: frozenset[str] | None = None,
        reserve: Reserve | None = None,
    ) -> Result[VaultInventory]:
        """Scan through an already-open root descriptor.

        ``hash_paths`` restricts which entries are hashed; ``None`` hashes everything the
        rules allow. ``reserve`` is charged the file size before every hash so callers can
        enforce a cumulative read budget without relying on wall-clock timing.
        """

        try:
            root_metadata = os.fstat(root_fd)
        except OSError:
            return err("IO_FAILURE")
        walked = walk_nodes(root_fd, rules)
        if not isinstance(walked, Ok):
            return walked
        result = walked.value
        bag = DiagnosticBag()
        bag.extend(result.diagnostics)
        entries: list[InventoryEntry] = []

        for node in result.nodes:
            if node.entry_type == "dir":
                continue
            entry = self._entry_for(
                node,
                rules,
                root_fd,
                root_metadata.st_dev,
                bag,
                hash_paths,
                reserve,
            )
            if entry is None:
                return err("INVALID_ARGUMENT")
            entries.append(entry)

        entries.sort(key=lambda item: item.path.value)
        return ok(
            VaultInventory(
                schema_version=INVENTORY_SCHEMA_VERSION,
                entries=tuple(entries),
                diagnostics=bag.items(),
                git_head=None,
                git_dirty=None,
                complete=not result.truncated,
            )
        )

    def _entry_for(
        self,
        node: WalkedNode,
        rules: InventoryRules,
        root_fd: int,
        root_device: int,
        bag: DiagnosticBag,
        hash_paths: frozenset[str] | None,
        reserve: Reserve | None,
    ) -> InventoryEntry | None:
        if node.entry_type == "symlink":
            return InventoryEntry(path=node.path, kind="symlink", size=node.size, link_count=node.link_count)
        if node.entry_type == "special":
            return InventoryEntry(path=node.path, kind="special", size=node.size, link_count=node.link_count)

        kind = _kind_for(node.path, rules.include_obsidian)
        media_type = media_type_for(node.path)
        if node.path.value.endswith(".MD"):
            bag.add(Diagnostic("non_lowercase_extension", "info", path=node.path))
        if kind == "note" and node.size > MAX_NOTE_BYTES:
            bag.add(Diagnostic("note_too_large", "warning", path=node.path))

        selected = hash_paths is None or node.path.value in hash_paths
        content_hash: ContentHash | None = None
        if selected and node.link_count == 1 and node.device == root_device:
            if node.size <= rules.max_hash_bytes:
                if reserve is not None and not reserve(node.size):
                    return None
                hashed = hash_regular(root_fd, node.path, limit=rules.max_hash_bytes)
                if isinstance(hashed, Ok):
                    content_hash = hashed.value
                else:
                    code: DiagnosticCode = (
                        "asset_too_large_to_hash" if hashed.error.code == "INVALID_ARGUMENT" else "hash_failed"
                    )
                    bag.add(Diagnostic(code, "warning", path=node.path, subject_ref=hashed.error.code))
            else:
                bag.add(Diagnostic("asset_too_large_to_hash", "warning", path=node.path))

        return InventoryEntry(
            path=node.path,
            kind=kind,
            size=node.size,
            content_hash=content_hash,
            media_type=media_type,
            note_id=None,
            link_count=node.link_count,
        )
