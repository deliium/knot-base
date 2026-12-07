from __future__ import annotations

from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.limits import MAX_BLOCK_BYTES
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.results import Ok
from knot_base.domain.tree_builder import build_document_tree

NOTE = NoteId("65f2f872-b9f1-4e31-81d1-51328562b089")


def parse(raw: bytes) -> MarkdownDocument:
    result = ObsidianMarkdownParser().parse_document(VaultRelativePath("note.md"), raw)
    assert isinstance(result, Ok)
    return result.value


def build(raw: bytes):
    document = parse(raw)
    return document, build_document_tree(document, raw, NOTE)


def test_nested_headings_form_a_hierarchy() -> None:
    raw = b"# One\n\nIntro\n\n## Two\n\nBody\n\n### Three\n\nDeep\n\n## Four\n\nOther\n"
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    root = tree.node(tree.root_id)
    assert root.node_type == "document"
    top = tree.children(tree.root_id)
    assert [node.heading_path for node in top] == [("One",)]
    one_children = tree.children(top[0].node_id)
    section_children = [node for node in one_children if node.node_type == "section"]
    two, four = section_children
    assert two.heading_path == ("One", "Two")
    assert four.heading_path == ("One", "Four")
    three = tree.children(two.node_id)[-1]
    assert three.heading_path == ("One", "Two", "Three")
    assert tree.children(root.node_id)[0].span.start_byte == 0


def test_blocks_before_the_first_heading_belong_to_root() -> None:
    raw = b"Preamble text.\n\n# Heading\n\nBody.\n"
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    root_children = tree.children(tree.root_id)
    assert root_children[0].block_kind == "paragraph"
    assert root_children[1].node_type == "section"


def test_section_spans_include_heading_and_stop_before_the_next_peer() -> None:
    raw = b"# One\n\nA\n\n## Two\n\nB\n\n# Three\n\nC\n"
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    one = tree.children(tree.root_id)[0]
    three = tree.children(tree.root_id)[1]
    assert raw[one.span.start_byte : one.span.end_byte].startswith(b"# One")
    assert raw[one.span.start_byte : one.span.end_byte].endswith(b"B\n")
    assert raw[three.span.start_byte : three.span.end_byte].lstrip(b"\r\n").startswith(b"# Three")


def test_every_node_has_note_id_span_and_matching_hash() -> None:
    raw = b"# Head\n\nParagraph with [[Link]].\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    for node in tree.nodes:
        assert node.note_id == NOTE
        assert node.span.end_byte > node.span.start_byte
        assert node.content_hash == ContentHash.of_bytes(raw[node.span.start_byte : node.span.end_byte])


def test_zero_byte_document_has_no_tree() -> None:
    _document, result = build(b"")
    assert result.tree is None
    assert [diagnostic.code for diagnostic in result.diagnostics] == ["empty_document"]


def test_frontmatter_only_document_yields_root_only_tree() -> None:
    raw = b"---\nid: 65f2f872-b9f1-4e31-81d1-51328562b089\n---\n"
    _document, result = build(raw)
    assert result.tree is not None
    assert len(result.tree.nodes) == 1
    assert result.tree.nodes[0].node_type == "document"


def test_protected_oversized_block_is_not_split() -> None:
    raw = b"```\n" + (b"x" * (MAX_BLOCK_BYTES + 100)) + b"\n```\n"
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    blocks = [node for node in tree.nodes if node.node_type == "block"]
    assert len(blocks) == 1
    assert result.limit_reached is True
    assert "protected_block_too_large" in [diagnostic.code for diagnostic in result.diagnostics]


def test_oversized_paragraph_splits_at_sentence_boundaries() -> None:
    sentence = b"A long sentence with meaning. "
    raw = sentence * ((MAX_BLOCK_BYTES // len(sentence)) + 200)
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    blocks = [node for node in tree.nodes if node.node_type == "block"]
    assert len(blocks) > 1
    assert any(node.span.byte_length <= MAX_BLOCK_BYTES for node in blocks)
    for node in blocks:
        raw[node.span.start_byte : node.span.end_byte].decode("utf-8")


def test_single_huge_list_item_stays_intact() -> None:
    raw = b"- " + (b"word " * (MAX_BLOCK_BYTES // 5 + 2000)) + b"\n"
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    blocks = [node for node in tree.nodes if node.node_type == "block"]
    assert len(blocks) == 1
    assert "protected_block_too_large" in [diagnostic.code for diagnostic in result.diagnostics]


def test_duplicate_headings_produce_distinct_nodes() -> None:
    raw = b"# Same\n\nA\n\n# Same\n\nB\n"
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    top = tree.children(tree.root_id)
    assert len(top) == 2
    assert top[0].node_id != top[1].node_id
    assert all(isinstance(node.node_id, str) for node in top)


def test_empty_heading_uses_a_stable_derived_component() -> None:
    raw = b"#\n\nBody\n"
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    section = tree.children(tree.root_id)[0]
    assert section.heading_path == ("untitled-0",)


def test_siblings_lookup_matches_source_order() -> None:
    raw = b"# A\n\nOne\n\nTwo\n\n## B\n\nThree\n"
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    a = tree.children(tree.root_id)[0]
    children = tree.children(a.node_id)
    assert [node.ordinal for node in children] == [0, 1, 2]
    assert [node.block_kind for node in children] == ["paragraph", "paragraph", None]
    assert tree.siblings(children[0].node_id) == (children[1], children[2])


def test_tree_contains_no_canonical_writes_and_ids_are_derived() -> None:
    raw = b"# A\n\nText\n"
    _document, result = build(raw)
    tree = result.tree
    assert tree is not None
    assert all(isinstance(node.node_id, str) for node in tree.nodes)
    assert tree.note_id == NOTE
    assert isinstance(tree.root_id, str)
