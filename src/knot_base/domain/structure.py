"""Canonical-note identity versus derived document-structure contracts.

Structural nodes describe a note's internal hierarchy. They are derived index data:
their identifiers are never written into canonical Markdown and are not note
identities. A ``DocumentTree`` stores parent-child edges only; siblings are derived
from the shared parent so the document hierarchy and the cross-note knowledge graph
stay separate concepts.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Literal

from knot_base.domain.identity import (
    ContentHash,
    NoteId,
    StructuralNodeId,
    VaultRelativePath,
)

NodeType = Literal["document", "section", "block"]
NewlineStyle = Literal["none", "lf", "crlf", "mixed"]
StructuralBlockKind = Literal[
    "paragraph",
    "heading",
    "table",
    "code",
    "formula",
    "image",
    "diagram",
    "callout",
    "list",
    "quote",
    "citation",
    "link",
    "attachment",
    "raw",
]

DOCUMENT_SCHEMA_VERSION = 1
MAX_HEADING_DEPTH = 64

NODE_TYPES = frozenset({"document", "section", "block"})
NEWLINE_STYLES = frozenset({"none", "lf", "crlf", "mixed"})
STRUCTURAL_BLOCK_KINDS = frozenset(
    {
        "paragraph",
        "heading",
        "table",
        "code",
        "formula",
        "image",
        "diagram",
        "callout",
        "list",
        "quote",
        "citation",
        "link",
        "attachment",
        "raw",
    }
)


@dataclass(frozen=True, slots=True, order=True)
class SourceSpan:
    """Half-open source range with UTF-8 byte offsets and Unicode line/column anchors.

    Byte offsets are 0-based over the immutable source bytes. Lines are 1-based and
    columns are 0-based Unicode code-point indexes. ``end_byte``, ``end_line`` and
    ``end_column`` are exclusive. This deliberately distinguishes bytes from
    characters so multi-byte UTF-8 and CRLF input remain representable.
    """

    start_byte: int
    end_byte: int
    start_line: int
    end_line: int
    start_column: int
    end_column: int

    def __post_init__(self) -> None:
        if self.start_byte < 0 or self.end_byte <= self.start_byte:
            raise ValueError("source span must be a nonempty half-open byte interval")
        if self.start_line < 1 or self.end_line < self.start_line:
            raise ValueError("source span lines are invalid")
        if self.start_column < 0 or self.end_column < 0:
            raise ValueError("source span columns must be nonnegative")
        if self.start_line == self.end_line and self.end_column < self.start_column:
            raise ValueError("a single-line span cannot end before it starts")

    @property
    def byte_length(self) -> int:
        return self.end_byte - self.start_byte


def detect_newline_style(raw: bytes) -> NewlineStyle:
    """Classify a byte payload without decoding or normalizing it."""

    crlf = raw.count(b"\r\n")
    lone_lf = raw.count(b"\n") - crlf
    lone_cr = raw.count(b"\r") - crlf
    styles = [crlf > 0, lone_lf > 0, lone_cr > 0]
    if not any(styles):
        return "none"
    if crlf and not lone_lf and not lone_cr:
        return "crlf"
    if lone_lf and not crlf and not lone_cr:
        return "lf"
    return "mixed"


@dataclass(frozen=True, slots=True, order=True)
class AssetHash:
    """A referenced asset whose bytes participate in derived-index invalidation."""

    path: VaultRelativePath
    content_hash: ContentHash


@dataclass(frozen=True, slots=True)
class StructuralNode:
    """One derived section or block belonging to exactly one canonical note."""

    node_id: StructuralNodeId
    note_id: NoteId
    parent_id: StructuralNodeId | None
    node_type: NodeType
    heading_path: tuple[str, ...]
    span: SourceSpan
    content_hash: ContentHash
    ordinal: int = 0
    block_kind: StructuralBlockKind | None = None

    def __post_init__(self) -> None:
        if not str(self.node_id):
            raise ValueError("structural node id is required")
        if self.node_type not in NODE_TYPES:
            raise ValueError("unknown structural node type")
        if len(self.heading_path) > MAX_HEADING_DEPTH:
            raise ValueError("heading path is too deep")
        if any(not heading.strip() for heading in self.heading_path):
            raise ValueError("heading path entries must be nonempty")
        if self.ordinal < 0:
            raise ValueError("structural ordinal must be nonnegative")
        if self.node_type == "document":
            if self.parent_id is not None:
                raise ValueError("a document node cannot have a parent")
            if self.block_kind is not None:
                raise ValueError("a document node cannot have a block kind")
            return
        if self.parent_id is None:
            raise ValueError("non-document structural nodes require a parent")
        if self.node_type == "block":
            if self.block_kind is None or self.block_kind not in STRUCTURAL_BLOCK_KINDS:
                raise ValueError("block nodes require a known structural block kind")
        elif self.block_kind is not None:
            raise ValueError("section nodes must not carry a block kind")


def derive_structural_node_id(
    *,
    note_id: NoteId,
    parent_id: StructuralNodeId | None,
    node_type: NodeType,
    ordinal: int,
    heading_path: tuple[str, ...],
    content_hash: ContentHash,
) -> StructuralNodeId:
    """Derive a deterministic, derived-only node identifier.

    The identifier is stable across ordinary reindexing of identical content and is
    deliberately independent of the note UUID. Editing a block, moving it under a
    different parent or changing its ordinal may legitimately invalidate it; no
    universal stability is promised. Canonical note UUIDs are never mutated.
    """

    if node_type not in NODE_TYPES:
        raise ValueError("unknown structural node type")
    if ordinal < 0:
        raise ValueError("structural ordinal must be nonnegative")
    payload = "\x1f".join(
        (
            str(note_id),
            str(parent_id) if parent_id is not None else "",
            node_type,
            str(ordinal),
            "\x1e".join(heading_path),
            content_hash.value,
        )
    )
    digest = hashlib.sha256(b"knot-base:structural-node:v1\x00" + payload.encode("utf-8")).hexdigest()
    return StructuralNodeId(digest)


@dataclass(frozen=True, slots=True, order=True)
class DocumentTreeEdge:
    """Ordered parent-to-child edge in a note's internal document hierarchy."""

    parent_id: StructuralNodeId
    child_id: StructuralNodeId
    ordinal: int

    def __post_init__(self) -> None:
        if not str(self.parent_id) or not str(self.child_id):
            raise ValueError("document tree edge endpoints are required")
        if self.parent_id == self.child_id:
            raise ValueError("a structural node cannot be its own parent")
        if self.ordinal < 0:
            raise ValueError("document tree ordinal must be nonnegative")


@dataclass(frozen=True, slots=True)
class DocumentTree:
    """Versioned structural document with an ordered, acyclic hierarchy."""

    schema_version: int
    note_id: NoteId
    raw_hash: ContentHash
    parser_version: str
    newline_style: NewlineStyle
    root_id: StructuralNodeId
    nodes: tuple[StructuralNode, ...]
    edges: tuple[DocumentTreeEdge, ...]
    asset_hashes: tuple[AssetHash, ...] = ()

    def __post_init__(self) -> None:
        if self.schema_version != DOCUMENT_SCHEMA_VERSION:
            raise ValueError("unsupported document tree schema version")
        if not self.parser_version.strip():
            raise ValueError("parser version is required")
        if self.newline_style not in NEWLINE_STYLES:
            raise ValueError("unknown newline style")
        if not self.nodes:
            raise ValueError("a document tree requires at least one node")
        if not str(self.root_id):
            raise ValueError("a document tree requires a root id")
        self._validate_asset_hashes()
        nodes = self._node_map()
        self._validate_nodes(nodes)
        self._validate_edges(nodes)
        self._validate_acyclic(nodes)

    def _validate_asset_hashes(self) -> None:
        if self.asset_hashes != tuple(sorted(self.asset_hashes)):
            raise ValueError("asset hashes must be sorted")
        paths = [str(asset.path) for asset in self.asset_hashes]
        if len(paths) != len(set(paths)):
            raise ValueError("asset hashes must reference unique paths")

    def _node_map(self) -> dict[StructuralNodeId, StructuralNode]:
        nodes: dict[StructuralNodeId, StructuralNode] = {}
        for node in self.nodes:
            if node.node_id in nodes:
                raise ValueError("duplicate structural node id")
            nodes[node.node_id] = node
        return nodes

    def _validate_nodes(self, nodes: dict[StructuralNodeId, StructuralNode]) -> None:
        root = nodes.get(self.root_id)
        if root is None or root.node_type != "document":
            raise ValueError("the root id must reference the document node")
        documents = [node for node in self.nodes if node.node_type == "document"]
        if len(documents) != 1:
            raise ValueError("a document tree requires exactly one document node")
        if any(node.note_id != self.note_id for node in self.nodes):
            raise ValueError("structural nodes cannot cross canonical note boundaries")
        for node in self.nodes:
            if node.node_id != self.root_id:
                if node.parent_id is None or node.parent_id not in nodes:
                    raise ValueError("structural node parent is missing")
                if node.parent_id == node.node_id:
                    raise ValueError("a structural node cannot parent itself")

    def _validate_edges(self, nodes: dict[StructuralNodeId, StructuralNode]) -> None:
        children: dict[StructuralNodeId, StructuralNodeId] = {}
        ordinals: dict[StructuralNodeId, set[int]] = {}
        for edge in self.edges:
            if edge.parent_id not in nodes or edge.child_id not in nodes:
                raise ValueError("document tree edge references a missing node")
            if edge.child_id in children:
                raise ValueError("a structural node can have only one parent edge")
            child = nodes[edge.child_id]
            if child.parent_id != edge.parent_id or child.ordinal != edge.ordinal:
                raise ValueError("document tree edge disagrees with its child node")
            if edge.ordinal in ordinals.setdefault(edge.parent_id, set()):
                raise ValueError("sibling ordinals must be unique")
            ordinals[edge.parent_id].add(edge.ordinal)
            children[edge.child_id] = edge.parent_id
        for node in self.nodes:
            if node.node_id == self.root_id:
                if node.node_id in children:
                    raise ValueError("the root node cannot have a parent edge")
            elif node.node_id not in children:
                raise ValueError("non-root nodes require a parent edge")

    def _validate_acyclic(self, nodes: dict[StructuralNodeId, StructuralNode]) -> None:
        for start in nodes:
            seen: set[StructuralNodeId] = set()
            current: StructuralNodeId | None = start
            while current is not None:
                if current in seen:
                    raise ValueError("document tree contains a cycle")
                seen.add(current)
                parent = nodes[current].parent_id
                current = parent

    def node(self, node_id: StructuralNodeId) -> StructuralNode:
        for node in self.nodes:
            if node.node_id == node_id:
                return node
        raise KeyError(str(node_id))

    def children(self, node_id: StructuralNodeId) -> tuple[StructuralNode, ...]:
        return tuple(sorted((node for node in self.nodes if node.parent_id == node_id), key=lambda node: node.ordinal))

    def siblings(self, node_id: StructuralNodeId) -> tuple[StructuralNode, ...]:
        node = self.node(node_id)
        if node.parent_id is None:
            return ()
        return tuple(sibling for sibling in self.children(node.parent_id) if sibling.node_id != node_id)
