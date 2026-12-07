from __future__ import annotations

from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.links import build_link_context, resolve_links
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.results import Ok
from knot_base.domain.vault import INVENTORY_SCHEMA_VERSION, InventoryEntry, VaultInventory, media_type_for

NOTE_A = NoteId("65f2f872-b9f1-4e31-81d1-51328562b089")
NOTE_B = NoteId("cb65b527-e1a0-4717-ad71-0791a24870eb")


def parse(path: str, raw: bytes) -> tuple[VaultRelativePath, MarkdownDocument]:
    result = ObsidianMarkdownParser().parse_document(VaultRelativePath(path), raw)
    assert isinstance(result, Ok)
    return VaultRelativePath(path), result.value


def inventory(paths: list[tuple[str, str]]) -> VaultInventory:
    entries = tuple(
        sorted(
            (
                InventoryEntry(
                    VaultRelativePath(path),
                    kind,  # type: ignore[arg-type]
                    len(path),
                    ContentHash("a" * 64),
                    media_type_for(VaultRelativePath(path)),
                )
                for path, kind in paths
            ),
            key=lambda item: item.path.value,
        )
    )
    return VaultInventory(INVENTORY_SCHEMA_VERSION, entries, (), None, None, True)


def report(raw: bytes, entries: list[tuple[str, str]], extra_documents=None, source: str = "Notes/a.md"):
    documents = [parse(source, raw)]
    if extra_documents:
        documents.extend(extra_documents)
    identities = tuple(
        (VaultRelativePath(path), NOTE_A if "a.md" in path else NOTE_B) for path, kind in entries if kind == "note"
    )
    context = build_link_context(inventory(entries), tuple(documents))
    return resolve_links(context, identities)


def test_exact_relative_basename_and_self_resolution() -> None:
    result = report(
        b"[[Notes/b.md]] [[./b.md]] [[b]] [[#Heading]]\n",
        [("Notes/a.md", "note"), ("Notes/b.md", "note")],
    )
    methods = [link.method for link in result.resolved]
    kinds = [link.target_kind for link in result.resolved]
    assert methods[0] == "exact_vault_path"
    assert methods[1] == "exact_relative_path"
    assert methods[2] == "exact_relative_path"
    assert kinds[3] == "self"


def test_unique_basename_resolves_when_no_path_matches() -> None:
    result = report(b"[[b]]\n", [("a.md", "note"), ("x/b.md", "note")], source="a.md")
    assert result.resolved[0].method == "basename_unique"
    assert result.resolved[0].target_path == VaultRelativePath("x/b.md")


def test_duplicate_basenames_are_ambiguous() -> None:
    result = report(b"[[b]]\n", [("Notes/a.md", "note"), ("x/b.md", "note"), ("y/b.md", "note")])
    assert result.resolved[0].target_kind == "ambiguous"
    assert "ambiguous_link" in [item.code for item in result.diagnostics]


def test_case_mismatch_is_reported_not_resolved() -> None:
    result = report(b"[[notes/B.md]]\n", [("Notes/a.md", "note"), ("Notes/b.md", "note")])
    assert result.resolved[0].target_kind == "unresolved"
    assert "case_mismatch_link" in [item.code for item in result.diagnostics]


def test_unsafe_targets_are_rejected_without_io() -> None:
    for target in ("[[../escape]]", "[[/absolute]]", "[[a\\b]]"):
        result = report((target + "\n").encode(), [("Notes/a.md", "note")])
        assert result.resolved[0].target_kind == "unresolved"
        assert "unsafe_link_target" in [item.code for item in result.diagnostics]


def test_anchors_resolve_and_missing_anchors_keep_the_note_target() -> None:
    other = parse("Notes/b.md", b"# Calibration\n\nText ^block\n")
    resolved = report(
        b"[[b#Calibration]] [[b#^block]] [[b#Missing]]\n",
        [("Notes/a.md", "note"), ("Notes/b.md", "note")],
        extra_documents=[other],
    )
    assert resolved.resolved[0].anchor_status == "resolved"
    assert resolved.resolved[1].block_status == "resolved"
    assert resolved.resolved[2].anchor_status == "missing"
    assert resolved.resolved[2].target_kind == "note"
    assert "unresolved_heading_anchor" in [item.code for item in resolved.diagnostics]


def test_asset_embed_and_note_transclusion() -> None:
    result = report(
        b"![[assets/pic.png]] ![[b]]\n",
        [("Notes/a.md", "note"), ("Notes/b.md", "note"), ("assets/pic.png", "attachment")],
    )
    assert result.resolved[0].target_kind == "attachment"
    assert result.resolved[1].target_kind == "note"
    assert "transclusion_not_expanded" in [item.code for item in result.diagnostics]


def test_external_and_source_links_are_classified_without_fetching() -> None:
    result = report(
        b"[site](https://example.test) [[source:abc]]\n",
        [("Notes/a.md", "note")],
    )
    assert result.resolved[0].target_kind == "external"
    assert result.resolved[1].target_kind == "source"
    assert "source_link_unresolved_until_v1_03" in [item.code for item in result.diagnostics]


def test_missing_note_and_attachment_are_reported() -> None:
    result = report(b"[[Missing]] ![[missing.png]]\n", [("Notes/a.md", "note")])
    codes = [item.code for item in result.diagnostics]
    assert "missing_link_target" in codes
    assert "missing_attachment" in codes


def test_resolution_is_sorted_deterministically() -> None:
    first = report(b"[[z]] [[a]]\n", [("Notes/a.md", "note"), ("z.md", "note"), ("a.md", "note")])
    second = report(b"[[z]] [[a]]\n", [("Notes/a.md", "note"), ("z.md", "note"), ("a.md", "note")])
    assert first.resolved == second.resolved
    spans = [link.ref_span.start_byte for link in first.resolved]
    assert spans == sorted(spans)
