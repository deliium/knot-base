from __future__ import annotations

import json

import pytest

from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.limits import MAX_DIAGNOSTICS_PER_RUN
from knot_base.domain.vault import (
    INVENTORY_SCHEMA_VERSION,
    InventoryEntry,
    InventoryRules,
    VaultInventory,
    inventory_digest,
    inventory_to_payload,
    is_markdown,
    media_type_for,
)

HASH = ContentHash("a" * 64)
NOTE_ID = NoteId("65f2f872-b9f1-4e31-81d1-51328562b089")


def _entry(path: str, *, kind: str = "note", size: int = 10, content_hash: ContentHash | None = HASH) -> InventoryEntry:
    return InventoryEntry(
        path=VaultRelativePath(path),
        kind=kind,  # type: ignore[arg-type]
        size=size,
        content_hash=content_hash,
        media_type=media_type_for(VaultRelativePath(path)),
        note_id=NOTE_ID if kind == "note" else None,
    )


def _inventory(*entries: InventoryEntry, diagnostics: tuple[Diagnostic, ...] = ()) -> VaultInventory:
    return VaultInventory(
        schema_version=INVENTORY_SCHEMA_VERSION,
        entries=tuple(sorted(entries, key=lambda item: item.path.value)),
        diagnostics=diagnostics,
        git_head=None,
        git_dirty=None,
        complete=True,
    )


def test_entries_must_be_sorted_and_unique() -> None:
    with pytest.raises(ValueError):
        VaultInventory(
            schema_version=1,
            entries=(_entry("b.md"), _entry("a.md")),
            diagnostics=(),
            git_head=None,
            git_dirty=None,
            complete=True,
        )
    with pytest.raises(ValueError):
        VaultInventory(
            schema_version=1,
            entries=(_entry("a.md"), _entry("a.md")),
            diagnostics=(),
            git_head=None,
            git_dirty=None,
            complete=True,
        )


def test_entry_validation() -> None:
    with pytest.raises(ValueError):
        InventoryEntry(path=VaultRelativePath("a.md"), kind="note", size=-1)
    with pytest.raises(ValueError):
        InventoryEntry(path=VaultRelativePath("a.md"), kind="note", size=1, link_count=0)
    with pytest.raises(ValueError):
        InventoryEntry(path=VaultRelativePath("a.png"), kind="attachment", size=1, note_id=NOTE_ID)


def test_inventory_digest_is_stable_and_content_sensitive() -> None:
    first = _inventory(_entry("a.md"), _entry("assets/x.png", kind="attachment", content_hash=None))
    second = _inventory(_entry("a.md"), _entry("assets/x.png", kind="attachment", content_hash=None))
    assert inventory_digest(first) == inventory_digest(second)

    changed_path = _inventory(_entry("b.md"), _entry("assets/x.png", kind="attachment", content_hash=None))
    assert inventory_digest(first) != inventory_digest(changed_path)

    changed_hash = _inventory(
        _entry("a.md", content_hash=ContentHash("b" * 64)),
        _entry("assets/x.png", kind="attachment", content_hash=None),
    )
    assert inventory_digest(first) != inventory_digest(changed_hash)

    changed_kind = _inventory(_entry("a.md", kind="metadata"), _entry("assets/x.png", kind="attachment"))
    assert inventory_digest(first) != inventory_digest(changed_kind)


def test_digest_ignores_note_id_diagnostics_and_git() -> None:
    base = _inventory(_entry("a.md"))
    assert inventory_digest(base) == inventory_digest(
        VaultInventory(
            schema_version=1,
            entries=base.entries,
            diagnostics=(Diagnostic("missing_link_target"),),
            git_head="0" * 40,
            git_dirty=True,
            complete=True,
        )
    )


def test_markdown_and_media_detection_is_case_sensitive() -> None:
    assert is_markdown(VaultRelativePath("Notes/a.md"))
    assert not is_markdown(VaultRelativePath("Notes/a.MD"))
    assert media_type_for(VaultRelativePath("a.md")) == "text/markdown"
    assert media_type_for(VaultRelativePath("a.MD")) == "application/octet-stream"
    assert media_type_for(VaultRelativePath("a.png")) == "image/png"
    assert media_type_for(VaultRelativePath("a.unknown")) == "application/octet-stream"


def test_payload_has_no_absolute_paths_and_sorts_keys() -> None:
    inventory = _inventory(_entry("a.md"))
    payload = inventory_to_payload(inventory)
    text = json.dumps(payload, sort_keys=True)
    assert "a.md" in text
    assert "/home/" not in text
    assert payload["schema_version"] == 1
    assert payload["complete"] is True
    assert isinstance(payload["digest"], str)
    entries = payload["entries"]
    assert isinstance(entries, list)
    assert entries[0]["path"] == "a.md"


def test_diagnostics_must_be_sorted_and_bounded() -> None:
    later = Diagnostic("duplicate_heading", subject_ref="second")
    earlier = Diagnostic("empty_heading_text")
    with pytest.raises(ValueError):
        VaultInventory(
            schema_version=1,
            entries=(_entry("a.md"),),
            diagnostics=(earlier, later),
            git_head=None,
            git_dirty=None,
            complete=True,
        )
    too_many = tuple(
        Diagnostic("duplicate_heading", subject_ref=str(index)) for index in range(MAX_DIAGNOSTICS_PER_RUN + 1)
    )
    with pytest.raises(ValueError):
        VaultInventory(
            schema_version=1,
            entries=(_entry("a.md"),),
            diagnostics=too_many,
            git_head=None,
            git_dirty=None,
            complete=True,
        )


def test_git_head_validation() -> None:
    with pytest.raises(ValueError):
        VaultInventory(schema_version=1, entries=(), diagnostics=(), git_head="ABC", git_dirty=None, complete=True)
    VaultInventory(schema_version=1, entries=(), diagnostics=(), git_head="a" * 40, git_dirty=False, complete=True)


def test_inventory_rules_validate() -> None:
    rules = InventoryRules(excluded_dirs=(VaultRelativePath("private"),))
    assert rules.max_entries > 0
    with pytest.raises(ValueError):
        InventoryRules(excluded_dirs=(VaultRelativePath("b"), VaultRelativePath("a")))
    with pytest.raises(ValueError):
        InventoryRules(max_entries=0)
