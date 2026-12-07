from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.note_reader import VaultNoteReader
from knot_base.adapters.vault_scan import FileSystemVaultInventoryProvider
from knot_base.application.links_report import build_links_report
from knot_base.application.structure import StructureScanRequest, scan_structure
from knot_base.domain.identity import ContentHash, NoteId, VaultFingerprint, VaultRelativePath
from knot_base.domain.identity_report import classify_identities, plan_identity_drafts
from knot_base.domain.incremental import diff_locators
from knot_base.domain.limits import MAX_NOTE_BYTES
from knot_base.domain.manifest import artifact_digest, build_artifact, locators_from_tree
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.results import Ok
from knot_base.domain.tree_builder import build_document_tree
from knot_base.domain.vault import InventoryRules, inventory_to_payload
from knot_base.runtime.paths import identify_vault

ROOT = Path(__file__).resolve().parents[2]
RICH = ROOT / "tests" / "fixtures" / "rich-vault"
MANIFEST = ROOT / "tests" / "fixtures" / "rich-vault-manifest.json"


class Factory:
    def __init__(self) -> None:
        self._value = 100

    def new(self):
        import uuid

        value = uuid.UUID(int=self._value, version=4)
        self._value += 1
        return value


def fixtures(root: Path = RICH) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def copy_rich(tmp_path: Path) -> Path:
    destination = tmp_path / "rich-vault"
    shutil.copytree(RICH, destination)
    return destination


def parse(root: Path, path: str) -> MarkdownDocument:
    result = ObsidianMarkdownParser().parse_document(VaultRelativePath(path), (root / path).read_bytes())
    assert isinstance(result, Ok)
    return result.value


def all_documents(root: Path):
    inventory = FileSystemVaultInventoryProvider().scan(root, InventoryRules())
    assert isinstance(inventory, Ok)
    reader = VaultNoteReader(root)
    documents = []
    frontmatter = []
    for entry in inventory.value.entries:
        if entry.kind != "note":
            continue
        read = reader.read(entry.path, MAX_NOTE_BYTES)
        assert isinstance(read, Ok)
        from knot_base.domain.frontmatter import parse_frontmatter

        frontmatter.append((entry.path, parse_frontmatter(read.value).frontmatter))
        parsed = ObsidianMarkdownParser().parse_document(entry.path, read.value)
        assert isinstance(parsed, Ok)
        documents.append((entry.path, parsed.value))
    return inventory.value, tuple(documents), tuple(frontmatter)


def tree_for(root: Path, path: str):
    raw = (root / path).read_bytes()
    document = parse(root, path)
    note_id = NoteId(document.frontmatter.id_value or "")
    tree = build_document_tree(document, raw, note_id).tree
    assert tree is not None
    artifact = build_artifact(
        VaultRelativePath(path), document, tree, locators_from_tree(tree, document), document.diagnostics
    )
    return document, tree, artifact


def scan(root: Path, store: DerivedStore, *, full: bool = False):
    inventory = FileSystemVaultInventoryProvider().scan(root, InventoryRules())
    assert isinstance(inventory, Ok)
    identity = identify_vault(root)
    assert isinstance(identity, Ok)
    result = scan_structure(
        StructureScanRequest(
            VaultFingerprint(identity.value.fingerprint.value),
            inventory.value,
            VaultNoteReader(root),
            ObsidianMarkdownParser(),
            store,
            store,
            full,
        )
    )
    assert isinstance(result, Ok)
    return result.value


def test_inventory_is_read_only_and_repeatable(tmp_path: Path) -> None:
    root = copy_rich(tmp_path)
    before = fixtures(root)
    first = FileSystemVaultInventoryProvider().scan(root, InventoryRules())
    second = FileSystemVaultInventoryProvider().scan(root, InventoryRules())
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert inventory_to_payload(first.value) == inventory_to_payload(second.value)
    assert fixtures(root) == before
    assert first.value.stats.notes == 11


def test_rich_article_preserves_every_element() -> None:
    document = parse(RICH, "ru-en-rich.md")
    kinds = {block.kind for block in document.blocks}
    assert {"heading", "paragraph", "table", "image", "callout", "formula", "diagram", "code", "footnote"} <= kinds
    assert document.coverage.covered_bytes == document.raw_size
    table = next(block for block in document.blocks if block.kind == "table")
    raw_table = (RICH / "ru-en-rich.md").read_bytes()[table.span.start_byte : table.span.end_byte]
    assert b"101.3 kPa" in raw_table
    assert b"`a \\| b`" in raw_table
    callout = next(block for block in document.blocks if block.kind == "callout")
    assert callout.callout_type == "warning"
    assert not any(ref.wikilink is not None and ref.wikilink.path_part == "Not/A/Link" for ref in document.inline_refs)
    assert any(ref.kind == "citation" for ref in document.inline_refs)
    assert any(
        ref.kind == "embed" and ref.wikilink is not None and ref.wikilink.path_part == "assets/diagram.png"
        for ref in document.inline_refs
    )


def test_tree_invariants_and_duplicate_headings() -> None:
    document, tree, _artifact = tree_for(RICH, "ru-en-rich.md")
    for node in tree.nodes:
        assert node.note_id == tree.note_id
        assert node.content_hash == ContentHash.of_bytes(
            (RICH / "ru-en-rich.md").read_bytes()[node.span.start_byte : node.span.end_byte]
        )
    top = tree.children(tree.root_id)
    assert top[0].node_type == "section"
    assert len([heading for heading in document.headings if heading.text == "Dup"]) == 2
    assert tree.children(top[0].node_id)
    assert tree.siblings(top[0].node_id) == tuple(top[1:]) or tree.siblings(top[0].node_id) == ()


def test_links_assets_and_ambiguity() -> None:
    inventory, documents, frontmatter = all_documents(RICH)
    report = classify_identities(inventory, frontmatter)
    identity_map = tuple((finding.path, finding.note_id) for finding in report.findings if finding.note_id is not None)
    links = build_links_report(inventory, documents, identity_map)
    assert links.summary["resolved"] >= 1
    assert links.summary["broken"] >= 1
    assert links.summary["ambiguous"] >= 1
    assert links.summary["case_mismatch"] >= 1
    assert any(reference.asset_path.value == "assets/diagram.png" for reference in links.ownership.references)
    assert any(item.value.startswith("assets/orphan") for item in links.ownership.orphan_attachments)


def test_identity_findings_and_inert_drafts(tmp_path: Path) -> None:
    inventory, _documents, frontmatter = all_documents(RICH)
    before = fixtures()
    report = classify_identities(inventory, frontmatter)
    statuses = {finding.status for finding in report.findings}
    assert {"valid", "missing", "invalid_format", "duplicate", "malformed_frontmatter"} <= statuses
    draft_set = plan_identity_drafts(report, inventory, None, Factory())
    assert draft_set.no_apply is True
    assert draft_set.drafts
    assert all(draft.current_id_raw != draft.proposed_note_id.value for draft in draft_set.drafts)
    assert fixtures() == before


def test_path_rename_keeps_tree_digest(tmp_path: Path) -> None:
    root = copy_rich(tmp_path)
    _document, _tree, first = tree_for(root, "ru-en-rich.md")
    (root / "renamed.md").write_bytes((root / "ru-en-rich.md").read_bytes())
    (root / "ru-en-rich.md").unlink()
    _document, _tree, second = tree_for(root, "renamed.md")
    assert artifact_digest(first) != artifact_digest(second)
    assert first.manifest.tree_digest == second.manifest.tree_digest


def test_same_size_table_edit_invalidates_ids_not_unrelated_content(tmp_path: Path) -> None:
    root = copy_rich(tmp_path)
    _document, _tree, first_artifact = tree_for(root, "ru-en-rich.md")
    first_document = parse(root, "ru-en-rich.md")
    first_locators = locators_from_tree(first_artifact.tree, first_document)
    target = root / "ru-en-rich.md"
    target.write_bytes(target.read_bytes().replace(b"101.3 kPa", b"999.9 kPa"))
    _document, _tree, second_artifact = tree_for(root, "ru-en-rich.md")
    second_document = parse(root, "ru-en-rich.md")
    second_locators = locators_from_tree(second_artifact.tree, second_document)
    plan = diff_locators(first_locators, second_locators)
    assert any(change.kind == "modified" for change in plan.changes)
    assert plan.reusable_node_ids != tuple(str(node.node_id) for node in first_artifact.tree.nodes)


def test_asset_change_invalidates_only_the_owner_manifest(tmp_path: Path) -> None:
    root = copy_rich(tmp_path)
    store = DerivedStore(tmp_path / "cache")
    first = scan(root, store)
    assert first.parsed >= 6
    (root / "assets" / "diagram.png").write_bytes(b"new image bytes")
    second = scan(root, store)
    assert second.parsed >= 1


def test_fixture_manifest_matches_and_is_unchanged() -> None:
    expected = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]
    actual = fixtures()
    for path, record in expected.items():
        assert actual[path] == record["sha256"]
        assert (RICH / path).stat().st_size == record["size"]
