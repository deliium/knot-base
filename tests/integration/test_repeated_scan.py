from __future__ import annotations

import hashlib
from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.note_reader import VaultNoteReader
from knot_base.adapters.vault_scan import FileSystemVaultInventoryProvider
from knot_base.application.structure import StructureScanRequest, scan_structure
from knot_base.domain.identity import VaultFingerprint
from knot_base.domain.results import Ok
from knot_base.domain.vault import InventoryRules
from knot_base.runtime.paths import identify_vault


def hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def run(vault: Path, store: DerivedStore):
    inventory = FileSystemVaultInventoryProvider().scan(vault, InventoryRules())
    assert isinstance(inventory, Ok)
    identity = identify_vault(vault)
    assert isinstance(identity, Ok)
    result = scan_structure(
        StructureScanRequest(
            VaultFingerprint(identity.value.fingerprint.value),
            inventory.value,
            VaultNoteReader(vault),
            ObsidianMarkdownParser(),
            store,
            store,
        )
    )
    assert isinstance(result, Ok)
    return result.value


def test_repeated_scan_is_byte_identical_and_read_only(tmp_path: Path, fixture_vault: Path) -> None:
    store = DerivedStore(tmp_path / "cache")
    before = hashes(fixture_vault)
    first = run(fixture_vault, store)
    second = run(fixture_vault, store)
    assert second.parsed == 0
    assert second.reused == 2
    assert [manifest.tree_digest for manifest in first.manifests] == [
        manifest.tree_digest for manifest in second.manifests
    ]
    assert hashes(fixture_vault) == before
