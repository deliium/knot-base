from __future__ import annotations

from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.note_reader import VaultNoteReader
from knot_base.adapters.vault_scan import FileSystemVaultInventoryProvider
from knot_base.application.structure import StructureScanRequest, scan_structure
from knot_base.domain.identity import CacheKey, VaultFingerprint
from knot_base.domain.results import Ok
from knot_base.domain.vault import InventoryRules, inventory_digest
from knot_base.runtime.paths import identify_vault


def scan(vault: Path, store: DerivedStore, *, full_rebuild: bool = False):
    inventory = FileSystemVaultInventoryProvider().scan(vault, InventoryRules())
    assert isinstance(inventory, Ok)
    identity = identify_vault(vault)
    assert isinstance(identity, Ok)
    request = StructureScanRequest(
        VaultFingerprint(identity.value.fingerprint.value),
        inventory.value,
        VaultNoteReader(vault),
        ObsidianMarkdownParser(),
        store,
        store,
        full_rebuild,
    )
    result = scan_structure(request)
    assert isinstance(result, Ok)
    return inventory.value, result.value


def test_unchanged_scan_reuses_everything(tmp_path: Path, fixture_vault: Path) -> None:
    store = DerivedStore(tmp_path / "cache")
    inventory, first = scan(fixture_vault, store)
    assert first.parsed == 2
    assert first.reused == 0
    _inventory, second = scan(fixture_vault, store)
    assert second.parsed == 0
    assert second.reused == 2
    assert [manifest.tree_digest for manifest in first.manifests] == [
        manifest.tree_digest for manifest in second.manifests
    ]
    assert second.checkpoint.inventory_digest == inventory_digest(inventory).value


def test_changed_note_is_the_only_one_reparsed(tmp_path: Path, fixture_vault: Path) -> None:
    store = DerivedStore(tmp_path / "cache")
    scan(fixture_vault, store)
    target = fixture_vault / "Atlas.md"
    target.write_bytes(target.read_bytes() + b"\nNew paragraph.\n")
    _inventory, result = scan(fixture_vault, store)
    assert result.parsed == 1
    assert result.reused == 1


def test_full_rebuild_reparses_but_keeps_tree_digests(tmp_path: Path, fixture_vault: Path) -> None:
    store = DerivedStore(tmp_path / "cache")
    _inventory, first = scan(fixture_vault, store)
    _inventory, second = scan(fixture_vault, store, full_rebuild=True)
    assert second.parsed == 2
    assert [manifest.tree_digest for manifest in first.manifests] == [
        manifest.tree_digest for manifest in second.manifests
    ]


def test_path_rename_keeps_tree_digest(tmp_path: Path, fixture_vault: Path) -> None:
    store = DerivedStore(tmp_path / "cache")
    _inventory, first = scan(fixture_vault, store)
    atlas = next(manifest for manifest in first.manifests if manifest.path.value == "Atlas.md")
    (fixture_vault / "Atlas.md").rename(fixture_vault / "AtlasRenamed.md")
    _inventory, second = scan(fixture_vault, store)
    renamed = next(manifest for manifest in second.manifests if manifest.path.value == "AtlasRenamed.md")
    assert renamed.tree_digest == atlas.tree_digest
    assert renamed.note_id == atlas.note_id


def test_duplicate_identity_is_skipped_without_a_tree(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("---\nid: 65f2f872-b9f1-4e31-81d1-51328562b089\n---\n# A\n", encoding="utf-8")
    (vault / "b.md").write_text("---\nid: 65f2f872-b9f1-4e31-81d1-51328562b089\n---\n# B\n", encoding="utf-8")
    store = DerivedStore(tmp_path / "cache")
    _inventory, result = scan(vault, store)
    assert result.parsed == 0
    assert result.skipped == 2
    assert result.manifests == ()


def test_checkpoint_records_completed_notes(tmp_path: Path, fixture_vault: Path) -> None:
    store = DerivedStore(tmp_path / "cache")
    _inventory, result = scan(fixture_vault, store)
    assert len(result.checkpoint.completed) == 2
    assert {record.path.value for record in result.checkpoint.completed} == {
        "Atlas.md",
        "Topics/Measurements.md",
    }


def test_parse_metadata_is_reused_independently_of_path(tmp_path: Path, fixture_vault: Path) -> None:
    class CountingParser:
        def __init__(self) -> None:
            self.calls = 0
            self._inner = ObsidianMarkdownParser()

        def parse_document(self, path, raw):
            self.calls += 1
            return self._inner.parse_document(path, raw)

    store = DerivedStore(tmp_path / "cache")
    parser = CountingParser()
    inventory = FileSystemVaultInventoryProvider().scan(fixture_vault, InventoryRules())
    assert isinstance(inventory, Ok)
    identity = identify_vault(fixture_vault)
    assert isinstance(identity, Ok)
    request = StructureScanRequest(
        VaultFingerprint(identity.value.fingerprint.value),
        inventory.value,
        VaultNoteReader(fixture_vault),
        parser,
        store,
        store,
    )
    assert isinstance(scan_structure(request), Ok)
    first_calls = parser.calls
    assert first_calls == 2

    structural = store.list_keys(CacheKey("structural"))
    assert isinstance(structural, Ok)
    for key in structural.value:
        assert isinstance(store.delete_key(key), Ok)

    assert isinstance(scan_structure(request), Ok)
    assert parser.calls == first_calls


def test_inventory_delta_is_reported(tmp_path: Path, fixture_vault: Path) -> None:
    store = DerivedStore(tmp_path / "cache")
    previous, _ = scan(fixture_vault, store)
    target = fixture_vault / "Atlas.md"
    target.write_bytes(target.read_bytes() + b"\nChanged.\n")
    current = FileSystemVaultInventoryProvider().scan(fixture_vault, InventoryRules())
    assert isinstance(current, Ok)
    identity = identify_vault(fixture_vault)
    assert isinstance(identity, Ok)
    request = StructureScanRequest(
        VaultFingerprint(identity.value.fingerprint.value),
        current.value,
        VaultNoteReader(fixture_vault),
        ObsidianMarkdownParser(),
        store,
        store,
        previous_inventory=previous,
    )
    result = scan_structure(request)
    assert isinstance(result, Ok)
    assert result.value.delta is not None
    assert any(path.value == "Atlas.md" for path in result.value.delta.modified)
