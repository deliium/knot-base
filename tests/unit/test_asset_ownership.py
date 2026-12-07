from __future__ import annotations

from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.application.links_report import build_links_report
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.links import asset_hashes_for_owners
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.results import Ok
from knot_base.domain.vault import INVENTORY_SCHEMA_VERSION, InventoryEntry, VaultInventory, media_type_for

NOTE = NoteId("65f2f872-b9f1-4e31-81d1-51328562b089")


def parse(path: str, raw: bytes) -> tuple[VaultRelativePath, MarkdownDocument]:
    result = ObsidianMarkdownParser().parse_document(VaultRelativePath(path), raw)
    assert isinstance(result, Ok)
    return VaultRelativePath(path), result.value


def entry(path: str, kind: str, content_hash: str | None = "a" * 64) -> InventoryEntry:
    return InventoryEntry(
        VaultRelativePath(path),
        kind,  # type: ignore[arg-type]
        len(path),
        ContentHash(content_hash) if content_hash is not None else None,
        media_type_for(VaultRelativePath(path)),
    )


def inventory(entries: list[InventoryEntry]) -> VaultInventory:
    return VaultInventory(
        INVENTORY_SCHEMA_VERSION,
        tuple(sorted(entries, key=lambda item: item.path.value)),
        (),
        None,
        None,
        True,
    )


def report(entries: list[InventoryEntry], documents: list[tuple[VaultRelativePath, MarkdownDocument]]):
    identities = tuple((item.path, NOTE) for item in entries if item.kind == "note")
    return build_links_report(inventory(entries), tuple(documents), identities)


def test_shared_asset_has_two_references_and_per_owner_hashes() -> None:
    documents = [
        parse("a.md", b"![[assets/pic.png]]\n"),
        parse("b.md", b"![[assets/pic.png]]\n"),
    ]
    entries = [
        entry("a.md", "note"),
        entry("b.md", "note"),
        entry("assets/pic.png", "attachment"),
    ]
    value = report(entries, documents)
    assert len(value.ownership.references) == 2
    own_a = asset_hashes_for_owners(inventory(entries), value.ownership, (VaultRelativePath("a.md"),))
    assert len(own_a) == 1
    assert own_a[0].path == VaultRelativePath("assets/pic.png")


def test_unreferenced_attachment_is_orphan_but_metadata_is_not() -> None:
    documents = [parse("a.md", b"![[assets/pic.png]]\n")]
    entries = [
        entry("a.md", "note"),
        entry("assets/pic.png", "attachment"),
        entry("orphan.txt", "attachment"),
        entry(".knowledge/originals/x", "original"),
        entry(".knowledge/policy.json", "metadata"),
    ]
    value = report(entries, documents)
    assert value.ownership.orphan_attachments == (VaultRelativePath("orphan.txt"),)


def test_missing_asset_has_no_hash() -> None:
    documents = [parse("a.md", b"![[assets/missing.png]]\n")]
    value = report([entry("a.md", "note")], documents)
    assert "assets/missing.png" in value.ownership.missing_attachments
    assert (
        asset_hashes_for_owners(inventory([entry("a.md", "note")]), value.ownership, (VaultRelativePath("a.md"),)) == ()
    )


def test_duplicate_basenames_are_reported_even_when_unlinked() -> None:
    documents = [parse("a.md", b"text\n")]
    entries = [
        entry("a.md", "note"),
        entry("x/pic.png", "attachment"),
        entry("y/pic.png", "attachment"),
    ]
    value = report(entries, documents)
    assert "pic.png" in value.ownership.duplicate_basenames
    assert {item.value for item in value.ownership.orphan_attachments} == {"x/pic.png", "y/pic.png"}


def test_unhashable_attachment_is_skipped() -> None:
    documents = [parse("a.md", b"![[assets/pic.png]]\n")]
    entries = [
        entry("a.md", "note"),
        entry("assets/pic.png", "attachment", content_hash=None),
    ]
    value = report(entries, documents)
    assert asset_hashes_for_owners(inventory(entries), value.ownership, (VaultRelativePath("a.md"),)) == ()


def test_asset_report_contains_no_absolute_paths() -> None:
    documents = [parse("a.md", b"![[assets/pic.png]]\n")]
    value = report(
        [entry("a.md", "note"), entry("assets/pic.png", "attachment")],
        documents,
    )
    for reference in value.ownership.references:
        assert not reference.asset_path.value.startswith("/")
        assert not reference.owner_path.value.startswith("/")
