"""Derive the v1-01 ``DocumentTree`` from the loss-aware Markdown IR."""

from __future__ import annotations

from dataclasses import dataclass

from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.identity import ContentHash, NoteId, StructuralNodeId
from knot_base.domain.markdown import (
    HeadingRecord,
    LineIndex,
    MarkdownBlock,
    MarkdownDocument,
    to_structural_block_kind,
)
from knot_base.domain.segmentation import segment_blocks
from knot_base.domain.structure import (
    DOCUMENT_SCHEMA_VERSION,
    DocumentTree,
    DocumentTreeEdge,
    StructuralNode,
    derive_structural_node_id,
)


@dataclass(frozen=True, slots=True)
class TreeBuildResult:
    tree: DocumentTree | None
    diagnostics: tuple[Diagnostic, ...]
    limit_reached: bool


@dataclass(frozen=True, slots=True)
class _Section:
    block: MarkdownBlock
    heading: HeadingRecord
    path: tuple[str, ...]
    span_end: int


def _heading_for(block: MarkdownBlock, headings: tuple[HeadingRecord, ...]) -> HeadingRecord | None:
    for heading in headings:
        if heading.span.start_byte == block.span.start_byte and heading.span.end_byte == block.span.end_byte:
            return heading
    return None


def _sections(document: MarkdownDocument, blocks: tuple[MarkdownBlock, ...], raw_size: int) -> dict[int, _Section]:
    sections: dict[int, _Section] = {}
    ancestors: list[tuple[int, tuple[str, ...]]] = []
    for index, block in enumerate(blocks):
        if block.kind != "heading":
            continue
        heading = _heading_for(block, document.headings)
        if heading is None:
            continue
        level = max(1, min(6, heading.level))
        while ancestors and ancestors[-1][0] >= level:
            ancestors.pop()
        text = heading.text.strip() or f"untitled-{block.ordinal}"
        path = (*([item[1][-1] for item in ancestors]), text)
        if len(path) > 64:
            path = path[-64:]
        end = raw_size
        for later in blocks[index + 1 :]:
            if later.kind == "heading" and (later.level or 1) <= level:
                end = later.span.start_byte
                break
        if end <= block.span.start_byte:
            end = block.span.end_byte
        sections[block.ordinal] = _Section(block, heading, path, end)
        ancestors.append((level, path))
    return sections


def build_document_tree(document: MarkdownDocument, raw: bytes, note_id: NoteId) -> TreeBuildResult:
    if ContentHash.of_bytes(raw) != document.raw_hash or len(raw) != document.raw_size:
        raise ValueError("raw bytes do not match the Markdown IR")
    if not raw:
        return TreeBuildResult(None, (Diagnostic("empty_document", "info"),), False)

    segmentation = segment_blocks(document.blocks, raw)
    blocks = segmentation.blocks
    sections = _sections(document, blocks, len(raw))
    lines = LineIndex(raw)
    root_id = derive_structural_node_id(
        note_id=note_id,
        parent_id=None,
        node_type="document",
        ordinal=0,
        heading_path=(),
        content_hash=document.raw_hash,
    )
    root = StructuralNode(
        node_id=root_id,
        note_id=note_id,
        parent_id=None,
        node_type="document",
        heading_path=(),
        span=lines.span(0, len(raw)),
        content_hash=document.raw_hash,
        ordinal=0,
        block_kind=None,
    )
    nodes: list[StructuralNode] = [root]
    edges: list[DocumentTreeEdge] = []
    children_count: dict[StructuralNodeId, int] = {}
    stack: list[tuple[int, StructuralNode]] = []
    section_nodes: dict[int, StructuralNode] = {}

    for block in blocks:
        if block.ordinal in sections:
            section = sections[block.ordinal]
            level = section.heading.level
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent = stack[-1][1] if stack else root
            ordinal = children_count.get(parent.node_id, 0)
            children_count[parent.node_id] = ordinal + 1
            span = lines.span(block.span.start_byte, section.span_end)
            content_hash = ContentHash.of_bytes(raw[span.start_byte : span.end_byte])
            node_id = derive_structural_node_id(
                note_id=note_id,
                parent_id=parent.node_id,
                node_type="section",
                ordinal=ordinal,
                heading_path=section.path,
                content_hash=content_hash,
            )
            node = StructuralNode(
                node_id=node_id,
                note_id=note_id,
                parent_id=parent.node_id,
                node_type="section",
                heading_path=section.path,
                span=span,
                content_hash=content_hash,
                ordinal=ordinal,
                block_kind=None,
            )
            nodes.append(node)
            edges.append(DocumentTreeEdge(parent.node_id, node.node_id, ordinal))
            section_nodes[block.ordinal] = node
            stack.append((level, node))
            continue

        parent = stack[-1][1] if stack else root
        heading_path = stack[-1][1].heading_path if stack else ()
        ordinal = children_count.get(parent.node_id, 0)
        children_count[parent.node_id] = ordinal + 1
        node_id = derive_structural_node_id(
            note_id=note_id,
            parent_id=parent.node_id,
            node_type="block",
            ordinal=ordinal,
            heading_path=heading_path,
            content_hash=block.content_hash,
        )
        node = StructuralNode(
            node_id=node_id,
            note_id=note_id,
            parent_id=parent.node_id,
            node_type="block",
            heading_path=heading_path,
            span=block.span,
            content_hash=block.content_hash,
            ordinal=ordinal,
            block_kind=to_structural_block_kind(block.kind),
        )
        nodes.append(node)
        edges.append(DocumentTreeEdge(parent.node_id, node.node_id, ordinal))

    diagnostics = list(segmentation.diagnostics)
    if document.limit_reached or segmentation.limit_reached:
        diagnostics.append(Diagnostic("parse_limit_reached", "warning"))
    tree = DocumentTree(
        schema_version=DOCUMENT_SCHEMA_VERSION,
        note_id=note_id,
        raw_hash=document.raw_hash,
        parser_version=document.parser_version,
        newline_style=document.newline_style,
        root_id=root_id,
        nodes=tuple(nodes),
        edges=tuple(edges),
        asset_hashes=(),
    )
    return TreeBuildResult(tree, tuple(diagnostics), document.limit_reached or segmentation.limit_reached)
