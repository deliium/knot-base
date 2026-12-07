from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from knot_base.domain.identity import ContentHash, NoteId, StructuralNodeId, VaultRelativePath
from knot_base.domain.structure import (
    STRUCTURAL_BLOCK_KINDS,
    AssetHash,
    DocumentTree,
    DocumentTreeEdge,
    SourceSpan,
    StructuralNode,
    derive_structural_node_id,
    detect_newline_style,
)

NOTE = NoteId.parse("65f2f872-b9f1-4e31-81d1-51328562b089")
OTHER_NOTE = NoteId.parse("cb65b527-e1a0-4717-ad71-0791a24870eb")
RAW_HASH = ContentHash.of_bytes(b"# Atlas\n")
SPAN = SourceSpan(0, 8, 1, 2, 0, 0)


def node(
    node_id: str,
    *,
    note_id: NoteId = NOTE,
    parent_id: str | None = None,
    node_type: str = "block",
    block_kind: str | None = "paragraph",
    ordinal: int = 0,
    content: bytes = b"block",
) -> StructuralNode:
    return StructuralNode(
        node_id=StructuralNodeId(node_id),
        note_id=note_id,
        parent_id=StructuralNodeId(parent_id) if parent_id is not None else None,
        node_type=node_type,  # type: ignore[arg-type]
        heading_path=("Atlas",),
        span=SPAN,
        content_hash=ContentHash.of_bytes(content),
        ordinal=ordinal,
        block_kind=block_kind,  # type: ignore[arg-type]
    )


def tree(nodes: tuple[StructuralNode, ...], edges: tuple[DocumentTreeEdge, ...]) -> DocumentTree:
    return DocumentTree(
        schema_version=1,
        note_id=NOTE,
        raw_hash=RAW_HASH,
        parser_version="parser-v1",
        newline_style="lf",
        root_id=StructuralNodeId("root"),
        nodes=nodes,
        edges=edges,
    )


def valid_tree() -> DocumentTree:
    root = node("root", node_type="document", block_kind=None)
    section = node("section", parent_id="root", node_type="section", block_kind=None)
    block = node("block", parent_id="section", node_type="block", block_kind="table")
    return tree(
        (root, section, block),
        (
            DocumentTreeEdge(StructuralNodeId("root"), StructuralNodeId("section"), 0),
            DocumentTreeEdge(StructuralNodeId("section"), StructuralNodeId("block"), 0),
        ),
    )


def test_valid_tree_exposes_ordered_children_and_siblings() -> None:
    document = valid_tree()
    assert [item.node_id for item in document.children(StructuralNodeId("root"))] == ["section"]
    assert [item.node_id for item in document.siblings(StructuralNodeId("block"))] == []
    assert document.node(StructuralNodeId("block")).block_kind == "table"
    with pytest.raises(KeyError):
        document.node(StructuralNodeId("missing"))


@pytest.mark.parametrize("block_kind", sorted(STRUCTURAL_BLOCK_KINDS))
def test_block_kinds_cover_rich_markdown_without_rewriting(block_kind: str) -> None:
    root = node("root", node_type="document", block_kind=None)
    block = node("block", parent_id="root", block_kind=block_kind)
    assert block.block_kind == block_kind
    assert tree((root, block), (DocumentTreeEdge(StructuralNodeId("root"), StructuralNodeId("block"), 0),))


def test_structural_node_ids_are_derived_and_do_not_change_note_identity() -> None:
    first = derive_structural_node_id(
        note_id=NOTE,
        parent_id=StructuralNodeId("root"),
        node_type="block",
        ordinal=2,
        heading_path=("Atlas", "Methods"),
        content_hash=ContentHash.of_bytes(b"text"),
    )
    same = derive_structural_node_id(
        note_id=NOTE,
        parent_id=StructuralNodeId("root"),
        node_type="block",
        ordinal=2,
        heading_path=("Atlas", "Methods"),
        content_hash=ContentHash.of_bytes(b"text"),
    )
    changed = derive_structural_node_id(
        note_id=NOTE,
        parent_id=StructuralNodeId("root"),
        node_type="block",
        ordinal=2,
        heading_path=("Atlas", "Methods"),
        content_hash=ContentHash.of_bytes(b"different"),
    )
    other_note = derive_structural_node_id(
        note_id=OTHER_NOTE,
        parent_id=StructuralNodeId("root"),
        node_type="block",
        ordinal=2,
        heading_path=("Atlas", "Methods"),
        content_hash=ContentHash.of_bytes(b"text"),
    )
    assert first == same
    assert first != changed
    assert first != other_note
    assert str(NOTE) == "65f2f872-b9f1-4e31-81d1-51328562b089"


def test_duplicate_node_ids_and_cross_note_nodes_are_rejected() -> None:
    root = node("root", node_type="document", block_kind=None)
    with pytest.raises(ValueError):
        tree((root, node("root", parent_id="root")), ())
    with pytest.raises(ValueError):
        tree((root, node("child", note_id=OTHER_NOTE, parent_id="root")), ())


def test_missing_parent_and_edge_disagreement_are_rejected() -> None:
    root = node("root", node_type="document", block_kind=None)
    with pytest.raises(ValueError):
        tree((root, node("child", parent_id="missing")), ())
    with pytest.raises(ValueError):
        tree(
            (root, node("child", parent_id="root", ordinal=1)),
            (DocumentTreeEdge(StructuralNodeId("root"), StructuralNodeId("child"), 0),),
        )


def test_cycles_are_rejected_at_the_contract_boundary() -> None:
    root = node("root", node_type="document", block_kind=None)
    first = node("a", parent_id="b")
    second = node("b", parent_id="a")
    with pytest.raises(ValueError, match="cycle"):
        tree(
            (root, first, second),
            (
                DocumentTreeEdge(StructuralNodeId("a"), StructuralNodeId("b"), 0),
                DocumentTreeEdge(StructuralNodeId("b"), StructuralNodeId("a"), 0),
            ),
        )


def test_asset_hashes_must_be_sorted_and_unique() -> None:
    root = node("root", node_type="document", block_kind=None)
    one = AssetHash(VaultRelativePath("assets/a.png"), ContentHash.of_bytes(b"a"))
    two = AssetHash(VaultRelativePath("assets/b.png"), ContentHash.of_bytes(b"b"))
    with pytest.raises(ValueError):
        DocumentTree(
            schema_version=1,
            note_id=NOTE,
            raw_hash=RAW_HASH,
            parser_version="parser-v1",
            newline_style="lf",
            root_id=StructuralNodeId("root"),
            nodes=(root,),
            edges=(),
            asset_hashes=(two, one),
        )
    with pytest.raises(ValueError):
        DocumentTree(
            schema_version=1,
            note_id=NOTE,
            raw_hash=RAW_HASH,
            parser_version="parser-v1",
            newline_style="lf",
            root_id=StructuralNodeId("root"),
            nodes=(root,),
            edges=(),
            asset_hashes=(one, one),
        )


def test_utf8_byte_offsets_are_not_codepoint_offsets() -> None:
    text = "café\nMermaid"
    assert len(text) == 12
    assert len(text.encode("utf-8")) == 13
    span = SourceSpan(0, 5, 1, 1, 0, 4)
    assert span.byte_length == 5
    assert text.encode("utf-8")[span.start_byte : span.end_byte].decode("utf-8") == "café"
    with pytest.raises(ValueError):
        SourceSpan(0, 0, 1, 1, 0, 0)


def test_newline_style_detection_preserves_lf_crlf_and_mixed_bytes() -> None:
    assert detect_newline_style(b"no newline") == "none"
    assert detect_newline_style(b"a\nb\n") == "lf"
    assert detect_newline_style(b"a\r\nb\r\n") == "crlf"
    assert detect_newline_style(b"a\r\nb\n") == "mixed"
    assert detect_newline_style(b"a\rb") == "mixed"


def test_structural_values_are_immutable() -> None:
    document = valid_tree()
    with pytest.raises(FrozenInstanceError):
        document.note_id = OTHER_NOTE  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        document.nodes[0].node_id = StructuralNodeId("other")  # type: ignore[misc]
