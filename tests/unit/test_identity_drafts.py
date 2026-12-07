from __future__ import annotations

import uuid
from pathlib import Path


class DeterministicFactory:
    def __init__(self, start: int = 1) -> None:
        self._next = start

    def new(self) -> uuid.UUID:
        value = uuid.UUID(int=self._next, version=4)
        self._next += 1
        return value


def test_publication_rejects_stale_or_unavailable_git_state(tmp_path: Path) -> None:
    from knot_base.adapters.derived_store import DerivedStore
    from knot_base.application.identity_plan import publish_identity_drafts
    from knot_base.domain.frontmatter import parse_frontmatter
    from knot_base.domain.identity import ContentHash, VaultFingerprint, VaultRelativePath
    from knot_base.domain.identity_report import classify_identities, plan_identity_drafts
    from knot_base.domain.results import Err
    from knot_base.domain.vault import INVENTORY_SCHEMA_VERSION, InventoryEntry, VaultInventory

    raw = b"---\nid: note-alpha\n---\n"
    entry = InventoryEntry(
        VaultRelativePath("a.md"),
        "note",
        len(raw),
        ContentHash.of_bytes(raw),
        "text/markdown",
    )
    inventory = VaultInventory(INVENTORY_SCHEMA_VERSION, (entry,), (), "b" * 40, False, True)
    report = classify_identities(inventory, ((VaultRelativePath("a.md"), parse_frontmatter(raw).frontmatter),))
    draft_set = plan_identity_drafts(report, inventory, inventory.git_head, DeterministicFactory())
    store = DerivedStore(tmp_path / "data")
    vault = VaultFingerprint("a" * 64)

    class Probe:
        def __init__(self, reason: str) -> None:
            self._reason = reason

        def probe(self, root):
            from knot_base.domain.git import GitState
            from knot_base.domain.results import Ok

            return Ok(GitState(False, None, None, None, (), False, self._reason))

    rejected = publish_identity_drafts(store, vault, tmp_path, inventory, draft_set, git_probe=Probe("git_missing"))
    assert isinstance(rejected, Err)
    assert rejected.error.code == "STALE_REVISION"
    assert not list((tmp_path / "data").rglob("set"))


def test_publication_allows_verified_non_git_root(tmp_path: Path) -> None:
    from knot_base.adapters.derived_store import DerivedStore
    from knot_base.application.identity_plan import publish_identity_drafts
    from knot_base.domain.frontmatter import parse_frontmatter
    from knot_base.domain.identity import ContentHash, VaultFingerprint, VaultRelativePath
    from knot_base.domain.identity_report import classify_identities, plan_identity_drafts
    from knot_base.domain.results import Ok
    from knot_base.domain.vault import INVENTORY_SCHEMA_VERSION, InventoryEntry, VaultInventory

    raw = b"---\nid: note-alpha\n---\n"
    entry = InventoryEntry(VaultRelativePath("a.md"), "note", len(raw), ContentHash.of_bytes(raw), "text/markdown")
    inventory = VaultInventory(INVENTORY_SCHEMA_VERSION, (entry,), (), None, None, True)
    report = classify_identities(inventory, ((VaultRelativePath("a.md"), parse_frontmatter(raw).frontmatter),))
    draft_set = plan_identity_drafts(report, inventory, None, DeterministicFactory())
    store = DerivedStore(tmp_path / "data")

    class Probe:
        def probe(self, root):
            from knot_base.domain.git import GitState

            return Ok(GitState(False, None, None, None, (), False, "not_a_repository"))

    published = publish_identity_drafts(
        store, VaultFingerprint("b" * 64), tmp_path, inventory, draft_set, git_probe=Probe()
    )
    assert isinstance(published, Ok)
    assert published.value is not None
    assert (tmp_path / "data" / published.value / "set").exists()


def test_publication_rejects_stale_inventory_digest(tmp_path: Path) -> None:
    from knot_base.adapters.derived_store import DerivedStore
    from knot_base.application.identity_plan import publish_identity_drafts
    from knot_base.domain.frontmatter import parse_frontmatter
    from knot_base.domain.identity import ContentHash, VaultFingerprint, VaultRelativePath
    from knot_base.domain.identity_report import classify_identities, plan_identity_drafts
    from knot_base.domain.results import Err
    from knot_base.domain.vault import INVENTORY_SCHEMA_VERSION, InventoryEntry, VaultInventory

    raw = b"---\nid: note-alpha\n---\n"
    entry = InventoryEntry(VaultRelativePath("a.md"), "note", len(raw), ContentHash.of_bytes(raw), "text/markdown")
    inventory = VaultInventory(INVENTORY_SCHEMA_VERSION, (entry,), (), None, None, True)
    report = classify_identities(inventory, ((VaultRelativePath("a.md"), parse_frontmatter(raw).frontmatter),))
    draft_set = plan_identity_drafts(report, inventory, None, DeterministicFactory())
    changed = InventoryEntry(
        VaultRelativePath("a.md"), "note", len(raw), ContentHash.of_bytes(raw + b"x"), "text/markdown"
    )
    current = VaultInventory(INVENTORY_SCHEMA_VERSION, (changed,), (), None, None, True)
    result = publish_identity_drafts(
        DerivedStore(tmp_path / "data"), VaultFingerprint("c" * 64), tmp_path, current, draft_set
    )
    assert isinstance(result, Err)
    assert result.error.code == "STALE_REVISION"
