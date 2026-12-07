"""Derived vault inventory values and deterministic content digests.

Inventory is read-only derived data. It never carries a vault root, device path or source
text and is safe to serialize under XDG. ``NoteId`` may be ``None`` until identity
classification runs.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Literal

from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.limits import (
    MAX_DIAGNOSTICS_PER_RUN,
    MAX_HASH_BYTES,
    MAX_INVENTORY_ENTRIES,
    MAX_WALK_DEPTH,
)
from knot_base.domain.structure import SourceSpan

INVENTORY_SCHEMA_VERSION = 1
_OBJECT_ID = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")

InventoryEntryKind = Literal[
    "note",
    "attachment",
    "metadata",
    "original",
    "ignored",
    "symlink",
    "special",
]

_MEDIA_TYPES: dict[str, str] = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".html": "text/html",
    ".htm": "text/html",
    ".json": "application/json",
    ".canvas": "application/json",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".wav": "audio/wav",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

KNOWN_MEDIA_TYPES = frozenset(_MEDIA_TYPES.values())


def _suffix(path: VaultRelativePath) -> str:
    name = path.value.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    if dot <= 0:
        return ""
    return name[dot:]


def is_markdown(path: VaultRelativePath) -> bool:
    return _suffix(path) == ".md"


def media_type_for(path: VaultRelativePath) -> str:
    return _MEDIA_TYPES.get(_suffix(path), "application/octet-stream")


@dataclass(frozen=True, slots=True)
class InventoryEntry:
    path: VaultRelativePath
    kind: InventoryEntryKind
    size: int
    content_hash: ContentHash | None = None
    media_type: str = "application/octet-stream"
    note_id: NoteId | None = None
    link_count: int = 1

    def __post_init__(self) -> None:
        if self.kind not in {
            "note",
            "attachment",
            "metadata",
            "original",
            "ignored",
            "symlink",
            "special",
        }:
            raise ValueError("unknown inventory entry kind")
        if not isinstance(self.size, int) or isinstance(self.size, bool) or self.size < 0:
            raise ValueError("inventory size must be nonnegative")
        if not isinstance(self.link_count, int) or isinstance(self.link_count, bool) or self.link_count < 1:
            raise ValueError("inventory link count must be at least one")
        if not self.media_type:
            raise ValueError("inventory media type is required")
        if self.note_id is not None and self.kind != "note":
            raise ValueError("only notes may carry a note id")


@dataclass(frozen=True, slots=True)
class InventoryRules:
    excluded_dirs: tuple[VaultRelativePath, ...] = ()
    include_obsidian: bool = False
    max_entries: int = MAX_INVENTORY_ENTRIES
    max_hash_bytes: int = MAX_HASH_BYTES
    max_depth: int = MAX_WALK_DEPTH

    def __post_init__(self) -> None:
        if len(self.excluded_dirs) > MAX_INVENTORY_ENTRIES:
            raise ValueError("too many excluded directories")
        if self.excluded_dirs != tuple(sorted(self.excluded_dirs)):
            raise ValueError("excluded directories must be sorted")
        if len({entry.value for entry in self.excluded_dirs}) != len(self.excluded_dirs):
            raise ValueError("excluded directories must be unique")
        for value, name in (
            (self.max_entries, "max_entries"),
            (self.max_hash_bytes, "max_hash_bytes"),
            (self.max_depth, "max_depth"),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{name} must be positive")


@dataclass(frozen=True, slots=True)
class InventoryStats:
    notes: int
    attachments: int
    metadata: int
    originals: int
    ignored: int
    symlinks: int
    special: int
    diagnostics: int
    diagnostics_by_severity: tuple[tuple[str, int], ...]

    @classmethod
    def from_inventory(cls, inventory: VaultInventory) -> InventoryStats:
        counts = {
            "note": 0,
            "attachment": 0,
            "metadata": 0,
            "original": 0,
            "ignored": 0,
            "symlink": 0,
            "special": 0,
        }
        for entry in inventory.entries:
            counts[entry.kind] += 1
        severities: dict[str, int] = {}
        for diagnostic in inventory.diagnostics:
            severities[diagnostic.severity] = severities.get(diagnostic.severity, 0) + 1
        return cls(
            notes=counts["note"],
            attachments=counts["attachment"],
            metadata=counts["metadata"],
            originals=counts["original"],
            ignored=counts["ignored"],
            symlinks=counts["symlink"],
            special=counts["special"],
            diagnostics=len(inventory.diagnostics),
            diagnostics_by_severity=tuple(sorted(severities.items())),
        )

    def to_payload(self) -> dict[str, object]:
        return {
            "notes": self.notes,
            "attachments": self.attachments,
            "metadata": self.metadata,
            "originals": self.originals,
            "ignored": self.ignored,
            "symlinks": self.symlinks,
            "special": self.special,
            "diagnostics": self.diagnostics,
            "diagnostics_by_severity": dict(self.diagnostics_by_severity),
        }


@dataclass(frozen=True, slots=True)
class VaultInventory:
    schema_version: int
    entries: tuple[InventoryEntry, ...]
    diagnostics: tuple[Diagnostic, ...]
    git_head: str | None
    git_dirty: bool | None
    complete: bool

    def __post_init__(self) -> None:
        if self.schema_version != INVENTORY_SCHEMA_VERSION:
            raise ValueError("unsupported inventory schema version")
        if len(self.entries) > MAX_INVENTORY_ENTRIES:
            raise ValueError("inventory exceeds the entry limit")
        paths = [entry.path.value for entry in self.entries]
        if paths != sorted(paths):
            raise ValueError("inventory entries must be sorted by path")
        if len(paths) != len(set(paths)):
            raise ValueError("inventory entries must have unique paths")
        if len(self.diagnostics) > MAX_DIAGNOSTICS_PER_RUN:
            raise ValueError("inventory diagnostics exceed the limit")
        ordered = tuple(sorted(self.diagnostics, key=lambda item: item.sort_key()))
        if self.diagnostics != ordered:
            raise ValueError("inventory diagnostics must be sorted")
        if self.git_head is not None and not _OBJECT_ID.match(self.git_head):
            raise ValueError("git head must be a lowercase object id")

    @property
    def stats(self) -> InventoryStats:
        return InventoryStats.from_inventory(self)


def inventory_digest(inventory: VaultInventory) -> ContentHash:
    """SHA-256 over content-relevant entry fields only.

    Diagnostics, Git state and canonical note ids are deliberately excluded: identity
    migration and worktree noise are not content changes.
    """

    payload = bytearray()
    payload.extend(f"knot-base:inventory:v{INVENTORY_SCHEMA_VERSION}\x00".encode())
    for entry in inventory.entries:
        payload.extend(entry.path.value.encode("utf-8"))
        payload.extend(b"\x1f")
        payload.extend(entry.kind.encode("ascii"))
        payload.extend(b"\x1f")
        payload.extend(str(entry.size).encode("ascii"))
        payload.extend(b"\x1f")
        payload.extend(entry.content_hash.value.encode("ascii") if entry.content_hash else b"")
        payload.extend(b"\x1f")
        payload.extend(entry.media_type.encode("ascii"))
        payload.extend(b"\x1e")
    return ContentHash(hashlib.sha256(payload).hexdigest())


def entry_to_payload(entry: InventoryEntry) -> dict[str, object]:
    return {
        "path": entry.path.value,
        "kind": entry.kind,
        "size": entry.size,
        "content_hash": entry.content_hash.value if entry.content_hash is not None else None,
        "media_type": entry.media_type,
        "note_id": entry.note_id.value if entry.note_id is not None else None,
        "link_count": entry.link_count,
    }


def inventory_to_payload(inventory: VaultInventory) -> dict[str, object]:
    return {
        "schema_version": inventory.schema_version,
        "entries": [entry_to_payload(entry) for entry in inventory.entries],
        "diagnostics": [diagnostic.to_payload() for diagnostic in inventory.diagnostics],
        "git": {
            "head": inventory.git_head,
            "dirty": inventory.git_dirty,
        },
        "complete": inventory.complete,
        "digest": inventory_digest(inventory).value,
        "stats": inventory.stats.to_payload(),
    }


@dataclass(frozen=True, slots=True)
class InventoryDelta:
    added: tuple[VaultRelativePath, ...]
    removed: tuple[VaultRelativePath, ...]
    modified: tuple[VaultRelativePath, ...]
    renamed: tuple[tuple[VaultRelativePath, VaultRelativePath], ...]
    unchanged: tuple[VaultRelativePath, ...]

    def __post_init__(self) -> None:
        for group in (self.added, self.removed, self.modified, self.unchanged):
            if list(group) != sorted(group):
                raise ValueError("inventory deltas must be sorted")
        if list(self.renamed) != sorted(self.renamed):
            raise ValueError("renamed pairs must be sorted")


def diff_inventories(previous: VaultInventory, current: VaultInventory) -> InventoryDelta:
    before = {entry.path.value: entry for entry in previous.entries}
    after = {entry.path.value: entry for entry in current.entries}
    added = [path for path in after if path not in before]
    removed = [path for path in before if path not in after]
    modified: list[str] = []
    unchanged: list[str] = []
    for path in sorted(set(before) & set(after)):
        old = before[path]
        new = after[path]
        if (
            old.kind != new.kind
            or old.media_type != new.media_type
            or old.size != new.size
            or old.content_hash != new.content_hash
        ):
            modified.append(path)
        else:
            unchanged.append(path)

    renamed: list[tuple[VaultRelativePath, VaultRelativePath]] = []
    signatures: dict[tuple[str, int, str], list[str]] = {}
    for path in removed:
        entry = before[path]
        if entry.content_hash is None:
            continue
        signature = (entry.kind, entry.size, entry.content_hash.value)
        signatures.setdefault(signature, []).append(path)
    used_old: set[str] = set()
    used_new: set[str] = set()
    for path in added:
        entry = after[path]
        if entry.content_hash is None:
            continue
        signature = (entry.kind, entry.size, entry.content_hash.value)
        candidates = [candidate for candidate in signatures.get(signature, []) if candidate not in used_old]
        if len(candidates) == 1:
            old_path = candidates[0]
            renamed.append((VaultRelativePath(old_path), VaultRelativePath(path)))
            used_old.add(old_path)
            used_new.add(path)

    remaining_added = [path for path in added if path not in used_new]
    remaining_removed = [path for path in removed if path not in used_old]
    return InventoryDelta(
        added=tuple(sorted(VaultRelativePath(path) for path in remaining_added)),
        removed=tuple(sorted(VaultRelativePath(path) for path in remaining_removed)),
        modified=tuple(sorted(VaultRelativePath(path) for path in modified)),
        renamed=tuple(sorted(renamed)),
        unchanged=tuple(sorted(VaultRelativePath(path) for path in unchanged)),
    )


def inventory_delta_to_payload(delta: InventoryDelta) -> dict[str, object]:
    return {
        "added": [path.value for path in delta.added],
        "removed": [path.value for path in delta.removed],
        "modified": [path.value for path in delta.modified],
        "renamed": [[old.value, new.value] for old, new in delta.renamed],
        "unchanged": [path.value for path in delta.unchanged],
    }


def inventory_from_payload(payload: object) -> VaultInventory:
    if not isinstance(payload, dict):
        raise ValueError("malformed inventory payload")
    if payload.get("schema_version") != INVENTORY_SCHEMA_VERSION:
        raise ValueError("unsupported inventory schema version")
    raw_entries = payload.get("entries")
    if not isinstance(raw_entries, list):
        raise ValueError("inventory entries are missing")
    entries: list[InventoryEntry] = []
    for item in raw_entries:
        if not isinstance(item, dict):
            raise ValueError("malformed inventory entry")
        raw_hash = item.get("content_hash")
        raw_note_id = item.get("note_id")
        entries.append(
            InventoryEntry(
                path=VaultRelativePath(str(item["path"])),
                kind=item["kind"],
                size=int(item["size"]),
                content_hash=ContentHash(str(raw_hash)) if raw_hash is not None else None,
                media_type=str(item["media_type"]),
                note_id=NoteId(str(raw_note_id)) if raw_note_id is not None else None,
                link_count=int(item.get("link_count", 1)),
            )
        )
    raw_diagnostics = payload.get("diagnostics", [])
    if not isinstance(raw_diagnostics, list):
        raise ValueError("malformed diagnostics")
    diagnostics: list[Diagnostic] = []
    for item in raw_diagnostics:
        if not isinstance(item, dict):
            raise ValueError("malformed diagnostic")
        span = None
        if item.get("start_byte") is not None and item.get("end_byte") is not None:
            span = SourceSpan(
                int(item["start_byte"]),
                int(item["end_byte"]),
                int(item.get("start_line", 1)),
                int(item.get("end_line", 1)),
                int(item.get("start_column", 0)),
                int(item.get("end_column", 0)),
            )
        diagnostics.append(
            Diagnostic(
                code=item["code"],
                severity=item.get("severity", "warning"),
                path=VaultRelativePath(str(item["path"])) if item.get("path") is not None else None,
                span=span,
                subject_ref=str(item["subject_ref"]) if item.get("subject_ref") is not None else None,
            )
        )
    git = payload.get("git", {})
    if not isinstance(git, dict):
        raise ValueError("malformed git state")
    complete = payload.get("complete", True)
    if not isinstance(complete, bool):
        raise ValueError("malformed completeness flag")
    return VaultInventory(
        schema_version=INVENTORY_SCHEMA_VERSION,
        entries=tuple(entries),
        diagnostics=tuple(diagnostics),
        git_head=git.get("head"),
        git_dirty=git.get("dirty"),
        complete=complete,
    )
