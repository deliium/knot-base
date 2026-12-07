from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.domain.identity import ContentHash, NoteId, SourceId, VaultRelativePath
from knot_base.domain.knowledge import EvidenceId, TemporalContext
from knot_base.domain.provenance import (
    Evidence,
    HttpOrigin,
    NoteAnchor,
    Source,
    SourceAnchor,
    VaultPathOrigin,
    archive_path_for,
    render_excerpt,
    validate_evidence,
)
from knot_base.domain.records import ByteSpan, SectionLabel, SourceRef
from knot_base.domain.results import Ok
from knot_base.domain.structure import AssetHash, DocumentTree, StructuralNode
from knot_base.domain.tree_builder import build_document_tree

NOTE = NoteId.parse("20000000-0000-4000-8000-000000000001")
OTHER_NOTE = NoteId.parse("20000000-0000-4000-8000-000000000002")
EVIDENCE_ID = EvidenceId.parse("30000000-0000-4000-8000-000000000001")
SOURCE_ID = SourceId("src-" + "a" * 64 + "-md")
IMAGE = VaultRelativePath("assets/specimen.png")
ANY_PATH = VaultRelativePath("note.md")
OTHER_PATH = VaultRelativePath("renamed/note.md")

TEXT = st.text(alphabet="ab é中\r\n\t.,-", min_size=1, max_size=40)


def parse_tree(raw: bytes, note_id: NoteId = NOTE, path: VaultRelativePath = ANY_PATH) -> DocumentTree:
    parsed = ObsidianMarkdownParser().parse_document(path, raw)
    assert isinstance(parsed, Ok)
    result = build_document_tree(parsed.value, raw, note_id)
    assert result.tree is not None
    return result.tree


def pick_node(tree: DocumentTree) -> StructuralNode:
    blocks = [node for node in tree.nodes if node.node_type == "block"]
    return blocks[0] if blocks else tree.node(tree.root_id)


def note_evidence(
    raw: bytes,
    tree: DocumentTree,
    *,
    binding: str = "current",
    node: StructuralNode | None = None,
    snapshot_hash: ContentHash | None = None,
    attachments: tuple[VaultRelativePath, ...] = (),
) -> Evidence:
    chosen = node if node is not None else pick_node(tree)
    start, end = chosen.span.start_byte, chosen.span.end_byte
    return Evidence(
        id=EVIDENCE_ID,
        anchor=NoteAnchor(
            note_id=tree.note_id,
            node_id=chosen.node_id,
            snapshot_hash=snapshot_hash if snapshot_hash is not None else tree.raw_hash,
            span=chosen.span,
            tree_schema_version=tree.schema_version,
            parser_version=tree.parser_version,
            binding=binding,  # type: ignore[arg-type]
        ),
        excerpt_hash=ContentHash.of_bytes(raw[start:end]),
        attribution="Fixture",
        temporal=TemporalContext(),
        attachments=attachments,
    )


@given(TEXT)
def test_note_anchor_remains_current_across_multibyte_and_crlf(text: str) -> None:
    raw = ("# Heading\n\n" + text + "\n").encode("utf-8")
    tree = parse_tree(raw)
    evidence = note_evidence(raw, tree)
    check = validate_evidence(evidence, raw, tree, {})
    assert check.state == "current"
    assert check.structurally_validated


@given(TEXT)
def test_crlf_round_trip_preserves_exact_excerpt(text: str) -> None:
    raw = ("# Heading\n\n" + text + "\n").replace("\n", "\r\n").encode("utf-8")
    tree = parse_tree(raw)
    evidence = note_evidence(raw, tree)
    check = validate_evidence(evidence, raw, tree, {})
    assert check.state == "current"
    excerpt = render_excerpt(evidence, raw)
    assert excerpt.state == "ok"
    start = evidence.anchor.span.start_byte  # type: ignore[union-attr]
    end = evidence.anchor.span.end_byte  # type: ignore[union-attr]
    assert excerpt.text == raw[start:end].decode("utf-8")


def test_note_rename_with_identical_bytes_keeps_the_anchor_current() -> None:
    raw = b"# Atlas\n\nMeasurement body.\n"
    tree = parse_tree(raw)
    evidence = note_evidence(raw, tree)
    renamed_tree = parse_tree(raw, path=OTHER_PATH)
    assert validate_evidence(evidence, raw, renamed_tree, {}).state == "current"


def test_two_trees_with_identical_headings_do_not_alias() -> None:
    raw = b"# Same heading\n\nSame body.\n"
    first = parse_tree(raw, NOTE)
    second = parse_tree(raw, OTHER_NOTE)
    evidence = note_evidence(raw, first)
    check = validate_evidence(evidence, raw, second, {})
    assert check.state == "invalid"
    assert check.reason == "wrong_note"


def test_changed_heading_and_bytes_make_a_current_anchor_stale() -> None:
    original = b"# Alpha\n\nBody.\n"
    tree = parse_tree(original)
    evidence = note_evidence(original, tree)
    edited = b"# Betax\n\nBody.\n"
    edited_tree = parse_tree(edited)
    check = validate_evidence(evidence, edited, edited_tree, {})
    assert check.state == "stale"
    assert check.reason == "note_snapshot_mismatch"


def test_wrong_snapshot_digest_is_stale() -> None:
    raw = b"# Alpha\n\nBody.\n"
    tree = parse_tree(raw)
    evidence = note_evidence(raw, tree, snapshot_hash=ContentHash.of_bytes(b"different"))
    assert validate_evidence(evidence, raw, tree, {}).state == "stale"


def test_archive_binding_is_historical_not_current() -> None:
    raw = b"# Alpha\n\nArchived body.\n"
    tree = parse_tree(raw)
    evidence = note_evidence(raw, tree, binding="archive")
    check = validate_evidence(evidence, raw, tree, {})
    assert check.state == "historical"
    assert check.structurally_validated


def test_archive_without_a_matching_tree_keeps_raw_provenance() -> None:
    raw = b"# Alpha\n\nArchived body.\n"
    tree = parse_tree(raw)
    evidence = note_evidence(raw, tree, binding="archive")
    check = validate_evidence(evidence, raw, None, {})
    assert check.state == "historical"
    assert check.reason == "archive_without_tree"
    assert not check.structurally_validated


def test_current_anchor_requires_a_tree() -> None:
    raw = b"# Alpha\n\nBody.\n"
    tree = parse_tree(raw)
    evidence = note_evidence(raw, tree)
    assert validate_evidence(evidence, raw, None, {}).state == "missing"


def test_missing_and_changed_images_are_explicit() -> None:
    raw = b"# Alpha\n\n![[assets/specimen.png]]\n"
    tree = parse_tree(raw)
    evidence = note_evidence(raw, tree, attachments=(IMAGE,))
    assert validate_evidence(evidence, raw, tree, {}).state == "missing"
    expected = ContentHash.of_bytes(b"image")
    with_assets = replace(tree, asset_hashes=(AssetHash(IMAGE, expected),))
    changed = {IMAGE: ContentHash.of_bytes(b"other image")}
    check = validate_evidence(evidence, raw, with_assets, changed)
    assert check.state == "invalid"
    assert check.reason == "attachment_digest_mismatch"
    assert validate_evidence(evidence, raw, with_assets, {IMAGE: expected}).state == "current"


def test_invalid_spans_and_missing_raw_are_reported() -> None:
    source_ref = SourceRef(SOURCE_ID, ContentHash.of_bytes(b"body"), "text/markdown", 4)
    source = Source(source_ref, VaultPathOrigin("vault_path", VaultRelativePath("sources/body.md")), None, "Fixture")
    evidence = Evidence(
        id=EVIDENCE_ID,
        anchor=SourceAnchor(source.ref.id, source.ref.content_hash, ByteSpan(1, 99), SectionLabel("Body")),
        excerpt_hash=ContentHash.of_bytes(b"x"),
        attribution="Fixture",
        temporal=TemporalContext(),
    )
    assert validate_evidence(evidence, b"body", None, {}).state == "invalid"
    assert validate_evidence(evidence, None, None, {}).state == "missing"


def test_offset_inside_a_codepoint_is_not_renderable_text() -> None:
    raw = b"# H\xc3\xa9\n"
    anchor = SourceAnchor(SOURCE_ID, ContentHash.of_bytes(raw), ByteSpan(4, 5))
    evidence = Evidence(
        id=EVIDENCE_ID,
        anchor=anchor,
        excerpt_hash=ContentHash.of_bytes(raw[4:5]),
        attribution="Fixture",
        temporal=TemporalContext(),
    )
    assert validate_evidence(evidence, raw, None, {}).state == "current"
    excerpt = render_excerpt(evidence, raw)
    assert excerpt.state == "not_text"
    assert excerpt.text is None


def test_large_excerpt_is_refused_without_truncation() -> None:
    raw = b"x" * 20
    anchor = SourceAnchor(SOURCE_ID, ContentHash.of_bytes(raw), ByteSpan(0, 20))
    evidence = Evidence(
        id=EVIDENCE_ID,
        anchor=anchor,
        excerpt_hash=ContentHash.of_bytes(raw),
        attribution="Fixture",
        temporal=TemporalContext(),
    )
    excerpt = render_excerpt(evidence, raw, max_bytes=8)
    assert excerpt.state == "excerpt_too_large"
    assert excerpt.byte_length == 20
    assert excerpt.text is None


def test_source_archive_path_and_http_origin_rules() -> None:
    raw = b"body"
    content_hash = ContentHash.of_bytes(raw)
    ref = SourceRef(SOURCE_ID, content_hash, "text/markdown", len(raw))
    archive = archive_path_for(content_hash)
    source = Source(ref, VaultPathOrigin("vault_path", VaultRelativePath("sources/body.md")), archive, "Source owner")
    assert source.archive_path == archive
    with pytest.raises(ValueError, match="content-addressed"):
        Source(ref, VaultPathOrigin("vault_path", VaultRelativePath("sources/body.md")), VaultRelativePath("x"), "Y")
    assert HttpOrigin("http_uri", "https://example.org/doc").uri == "https://example.org/doc"
    for uri in (
        "http://user:secret@example.org/doc",
        "https://example.org/doc?q=1",
        "https://example.org/doc#frag",
        "ftp://example.org/doc",
        "relative/path",
    ):
        with pytest.raises(ValueError):
            HttpOrigin("http_uri", uri)


def test_evidence_confidence_and_attachment_order_are_checked() -> None:
    raw = b"# Alpha\n\nBody.\n"
    tree = parse_tree(raw)
    evidence = note_evidence(raw, tree)
    with pytest.raises(ValueError, match="between zero and one"):
        replace(evidence, confidence=1.5)
    with pytest.raises(ValueError, match="finite number"):
        replace(evidence, confidence=True)
    with pytest.raises(ValueError, match="must be sorted"):
        replace(evidence, attachments=(VaultRelativePath("b.png"), VaultRelativePath("a.png")))


@given(TEXT)
def test_every_picked_node_anchor_round_trips_its_exact_bytes(text: str) -> None:
    raw = ("# Heading\n\n" + text + "\n").encode("utf-8")
    tree = parse_tree(raw)
    for node in tree.nodes:
        if node.node_type == "block":
            evidence = note_evidence(raw, tree, node=node)
            start, end = node.span.start_byte, node.span.end_byte
            assert evidence.excerpt_hash == ContentHash.of_bytes(raw[start:end])
            assert validate_evidence(evidence, raw, tree, {}).state in {"current", "historical"}
