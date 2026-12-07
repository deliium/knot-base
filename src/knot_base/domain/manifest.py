"""Versioned structural manifest values and derived-node locators.

A ``NodeLocator`` records how to recognise equivalent content across revisions without
pretending derived node ids are canonical identity.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import cast

from knot_base.domain.diagnostics import Diagnostic, DiagnosticCode
from knot_base.domain.identity import ContentHash, NoteId, StructuralNodeId, VaultRelativePath
from knot_base.domain.markdown import CoverageReport, MarkdownDocument
from knot_base.domain.structure import (
    DOCUMENT_SCHEMA_VERSION,
    AssetHash,
    DocumentTree,
    DocumentTreeEdge,
    NewlineStyle,
    SourceSpan,
    StructuralNode,
)

STRUCTURE_MANIFEST_SCHEMA_VERSION = 1
LocatorKey = tuple[str, tuple[str, ...], str, str, int]


@dataclass(frozen=True, slots=True)
class NodeLocator:
    node_id: StructuralNodeId
    parent_id: StructuralNodeId | None
    node_type: str
    heading_path: tuple[str, ...]
    ordinal: int
    block_kind: str | None
    span: SourceSpan
    content_hash: ContentHash
    anchor: str | None = None
    occurrence: int = 0

    def __post_init__(self) -> None:
        if self.node_type not in {"document", "section", "block"}:
            raise ValueError("unknown locator node type")
        if self.ordinal < 0 or self.occurrence < 0:
            raise ValueError("locator ordinals must be nonnegative")

    @property
    def locator_key(self) -> LocatorKey:
        return (
            self.node_type,
            self.heading_path,
            self.block_kind or "",
            self.anchor or "",
            self.occurrence,
        )


def _anchor_for(node: StructuralNode, document: MarkdownDocument) -> str | None:
    if node.node_type == "section":
        for heading in document.headings:
            if heading.span.start_byte == node.span.start_byte:
                return heading.anchor
        return None
    for anchor in document.block_anchors:
        if node.span.start_byte <= anchor.span.start_byte and anchor.span.end_byte <= node.span.end_byte:
            return anchor.block_id
    return None


def locators_from_tree(tree: DocumentTree, document: MarkdownDocument) -> tuple[NodeLocator, ...]:
    ordered = sorted(tree.nodes, key=lambda node: (node.span.start_byte, node.ordinal, str(node.node_id)))
    occurrences: dict[tuple[str, tuple[str, ...], str, str], int] = {}
    locators: list[NodeLocator] = []
    for node in ordered:
        anchor = _anchor_for(node, document)
        key = (
            node.node_type,
            node.heading_path,
            node.block_kind or "",
            "" if node.node_type == "section" else anchor or "",
        )
        occurrence = occurrences.get(key, 0)
        occurrences[key] = occurrence + 1
        locators.append(
            NodeLocator(
                node_id=node.node_id,
                parent_id=node.parent_id,
                node_type=node.node_type,
                heading_path=node.heading_path,
                ordinal=node.ordinal,
                block_kind=node.block_kind,
                span=node.span,
                content_hash=node.content_hash,
                anchor=anchor,
                occurrence=occurrence,
            )
        )
    return tuple(locators)


@dataclass(frozen=True, slots=True)
class NoteStructureManifest:
    schema_version: int
    path: VaultRelativePath
    note_id: NoteId
    raw_hash: ContentHash
    raw_size: int
    newline_style: NewlineStyle
    parser_version: str
    document_schema_version: int
    tree_digest: str
    node_locators: tuple[NodeLocator, ...]
    asset_hashes: tuple[AssetHash, ...]
    diagnostics: tuple[Diagnostic, ...]
    coverage: CoverageReport
    limit_reached: bool

    def __post_init__(self) -> None:
        if self.schema_version != STRUCTURE_MANIFEST_SCHEMA_VERSION:
            raise ValueError("unsupported manifest schema version")
        if self.document_schema_version != DOCUMENT_SCHEMA_VERSION:
            raise ValueError("unsupported document schema version")
        if self.raw_size < 0:
            raise ValueError("manifest size must be nonnegative")
        if not self.parser_version.strip():
            raise ValueError("parser version is required")
        if len(self.tree_digest) != 64 or any(char not in "0123456789abcdef" for char in self.tree_digest):
            raise ValueError("tree digest must be 64 lowercase hex characters")
        if self.asset_hashes != tuple(sorted(self.asset_hashes)):
            raise ValueError("asset hashes must be sorted")
        if len({asset.path.value for asset in self.asset_hashes}) != len(self.asset_hashes):
            raise ValueError("asset hashes must be unique")
        if list(self.node_locators) != sorted(
            self.node_locators, key=lambda item: (item.span.start_byte, item.ordinal, str(item.node_id))
        ):
            raise ValueError("node locators must be sorted")


@dataclass(frozen=True, slots=True)
class StructuralArtifact:
    manifest: NoteStructureManifest
    tree: DocumentTree


@dataclass(frozen=True, slots=True)
class PruneResult:
    deleted: int
    kept: int
    bytes_freed: int
    over_limit: bool = False

    def __post_init__(self) -> None:
        if self.deleted < 0 or self.kept < 0 or self.bytes_freed < 0:
            raise ValueError("prune counts must be nonnegative")


def _span_to_payload(span: SourceSpan) -> list[int]:
    return [span.start_byte, span.end_byte, span.start_line, span.end_line, span.start_column, span.end_column]


def _span_from_payload(payload: object) -> SourceSpan:
    if not isinstance(payload, list) or len(payload) != 6 or not all(isinstance(value, int) for value in payload):
        raise ValueError("malformed source span")
    return SourceSpan(*payload)


def _asset_to_payload(asset: AssetHash) -> dict[str, str]:
    return {"path": asset.path.value, "content_hash": asset.content_hash.value}


def _asset_from_payload(payload: object) -> AssetHash:
    if not isinstance(payload, dict):
        raise ValueError("malformed asset hash")
    return AssetHash(VaultRelativePath(str(payload["path"])), ContentHash(str(payload["content_hash"])))


def tree_to_payload(tree: DocumentTree) -> dict[str, object]:
    return {
        "schema_version": tree.schema_version,
        "note_id": tree.note_id.value,
        "raw_hash": tree.raw_hash.value,
        "parser_version": tree.parser_version,
        "newline_style": tree.newline_style,
        "root_id": str(tree.root_id),
        "nodes": [
            {
                "node_id": str(node.node_id),
                "note_id": node.note_id.value,
                "parent_id": str(node.parent_id) if node.parent_id is not None else None,
                "node_type": node.node_type,
                "heading_path": list(node.heading_path),
                "span": _span_to_payload(node.span),
                "content_hash": node.content_hash.value,
                "ordinal": node.ordinal,
                "block_kind": node.block_kind,
            }
            for node in tree.nodes
        ],
        "edges": [
            {"parent_id": str(edge.parent_id), "child_id": str(edge.child_id), "ordinal": edge.ordinal}
            for edge in tree.edges
        ],
        "asset_hashes": [_asset_to_payload(asset) for asset in tree.asset_hashes],
    }


def tree_from_payload(payload: object) -> DocumentTree:
    if not isinstance(payload, dict):
        raise ValueError("malformed document tree payload")
    if payload.get("schema_version") != DOCUMENT_SCHEMA_VERSION:
        raise ValueError("unsupported document tree schema version")
    nodes = tuple(
        StructuralNode(
            node_id=StructuralNodeId(str(item["node_id"])),
            note_id=NoteId(str(item["note_id"])),
            parent_id=StructuralNodeId(str(item["parent_id"])) if item.get("parent_id") is not None else None,
            node_type=item["node_type"],
            heading_path=tuple(str(value) for value in item["heading_path"]),
            span=_span_from_payload(item["span"]),
            content_hash=ContentHash(str(item["content_hash"])),
            ordinal=int(item["ordinal"]),
            block_kind=item.get("block_kind"),
        )
        for item in payload["nodes"]
    )
    edges = tuple(
        DocumentTreeEdge(
            StructuralNodeId(str(item["parent_id"])),
            StructuralNodeId(str(item["child_id"])),
            int(item["ordinal"]),
        )
        for item in payload["edges"]
    )
    assets = tuple(_asset_from_payload(item) for item in payload.get("asset_hashes", []))
    return DocumentTree(
        schema_version=int(payload["schema_version"]),
        note_id=NoteId(str(payload["note_id"])),
        raw_hash=ContentHash(str(payload["raw_hash"])),
        parser_version=str(payload["parser_version"]),
        newline_style=payload["newline_style"],
        root_id=StructuralNodeId(str(payload["root_id"])),
        nodes=nodes,
        edges=edges,
        asset_hashes=assets,
    )


def tree_digest(tree: DocumentTree) -> str:
    encoded = json.dumps(tree_to_payload(tree), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def locator_to_payload(locator: NodeLocator) -> dict[str, object]:
    return {
        "node_id": str(locator.node_id),
        "parent_id": str(locator.parent_id) if locator.parent_id is not None else None,
        "node_type": locator.node_type,
        "heading_path": list(locator.heading_path),
        "ordinal": locator.ordinal,
        "block_kind": locator.block_kind,
        "span": _span_to_payload(locator.span),
        "content_hash": locator.content_hash.value,
        "anchor": locator.anchor,
        "occurrence": locator.occurrence,
    }


def locator_from_payload(payload: object) -> NodeLocator:
    if not isinstance(payload, dict):
        raise ValueError("malformed locator payload")
    return NodeLocator(
        node_id=StructuralNodeId(str(payload["node_id"])),
        parent_id=StructuralNodeId(str(payload["parent_id"])) if payload.get("parent_id") is not None else None,
        node_type=str(payload["node_type"]),
        heading_path=tuple(str(item) for item in payload["heading_path"]),
        ordinal=int(payload["ordinal"]),
        block_kind=str(payload["block_kind"]) if payload.get("block_kind") is not None else None,
        span=_span_from_payload(payload["span"]),
        content_hash=ContentHash(str(payload["content_hash"])),
        anchor=str(payload["anchor"]) if payload.get("anchor") is not None else None,
        occurrence=int(payload["occurrence"]),
    )


def build_artifact(
    path: VaultRelativePath,
    document: MarkdownDocument,
    tree: DocumentTree,
    locators: tuple[NodeLocator, ...],
    diagnostics: tuple[Diagnostic, ...],
    asset_hashes: tuple[AssetHash, ...] = (),
) -> StructuralArtifact:
    manifest = NoteStructureManifest(
        schema_version=STRUCTURE_MANIFEST_SCHEMA_VERSION,
        path=path,
        note_id=tree.note_id,
        raw_hash=document.raw_hash,
        raw_size=document.raw_size,
        newline_style=document.newline_style,
        parser_version=document.parser_version,
        document_schema_version=DOCUMENT_SCHEMA_VERSION,
        tree_digest=tree_digest(tree),
        node_locators=tuple(sorted(locators, key=lambda item: (item.span.start_byte, item.ordinal, str(item.node_id)))),
        asset_hashes=tuple(sorted(asset_hashes)),
        diagnostics=tuple(sorted(diagnostics, key=lambda item: item.sort_key())),
        coverage=document.coverage,
        limit_reached=document.limit_reached,
    )
    return StructuralArtifact(manifest, tree)


def manifest_to_payload(manifest: NoteStructureManifest) -> dict[str, object]:
    return {
        "schema_version": manifest.schema_version,
        "path": manifest.path.value,
        "note_id": manifest.note_id.value,
        "raw_hash": manifest.raw_hash.value,
        "raw_size": manifest.raw_size,
        "newline_style": manifest.newline_style,
        "parser_version": manifest.parser_version,
        "document_schema_version": manifest.document_schema_version,
        "tree_digest": manifest.tree_digest,
        "node_locators": [locator_to_payload(locator) for locator in manifest.node_locators],
        "asset_hashes": [_asset_to_payload(asset) for asset in manifest.asset_hashes],
        "diagnostics": [diagnostic.to_payload() for diagnostic in manifest.diagnostics],
        "coverage": {
            "regions": [
                {"kind": region.kind, "span": _span_to_payload(region.span)} for region in manifest.coverage.regions
            ],
            "exempt_spans": [_span_to_payload(span) for span in manifest.coverage.exempt_spans],
            "unmapped_spans": [_span_to_payload(span) for span in manifest.coverage.unmapped_spans],
            "total_bytes": manifest.coverage.total_bytes,
            "covered_bytes": manifest.coverage.covered_bytes,
        },
        "limit_reached": manifest.limit_reached,
    }


def artifact_to_payload(artifact: StructuralArtifact) -> dict[str, object]:
    return {"manifest": manifest_to_payload(artifact.manifest), "tree": tree_to_payload(artifact.tree)}


def artifact_from_payload(payload: object) -> StructuralArtifact:
    if not isinstance(payload, dict):
        raise ValueError("malformed artifact payload")
    manifest_payload = payload.get("manifest")
    tree_payload = payload.get("tree")
    if not isinstance(manifest_payload, dict):
        raise ValueError("malformed manifest payload")
    tree = tree_from_payload(tree_payload)
    if tree_digest(tree) != manifest_payload.get("tree_digest"):
        raise ValueError("tree digest mismatch")
    from knot_base.domain.markdown import CoverageRegion, CoverageReport

    coverage_payload = manifest_payload["coverage"]
    if not isinstance(coverage_payload, dict):
        raise ValueError("malformed coverage payload")
    coverage = CoverageReport(
        regions=tuple(
            CoverageRegion(item["kind"], _span_from_payload(item["span"])) for item in coverage_payload["regions"]
        ),
        exempt_spans=tuple(_span_from_payload(span) for span in coverage_payload["exempt_spans"]),
        unmapped_spans=tuple(_span_from_payload(span) for span in coverage_payload["unmapped_spans"]),
        total_bytes=int(coverage_payload["total_bytes"]),
        covered_bytes=int(coverage_payload["covered_bytes"]),
    )
    manifest = NoteStructureManifest(
        schema_version=int(manifest_payload["schema_version"]),
        path=VaultRelativePath(str(manifest_payload["path"])),
        note_id=NoteId(str(manifest_payload["note_id"])),
        raw_hash=ContentHash(str(manifest_payload["raw_hash"])),
        raw_size=int(manifest_payload["raw_size"]),
        newline_style=manifest_payload["newline_style"],
        parser_version=str(manifest_payload["parser_version"]),
        document_schema_version=int(manifest_payload["document_schema_version"]),
        tree_digest=str(manifest_payload["tree_digest"]),
        node_locators=tuple(locator_from_payload(item) for item in manifest_payload["node_locators"]),
        asset_hashes=tuple(_asset_from_payload(item) for item in manifest_payload["asset_hashes"]),
        diagnostics=tuple(
            Diagnostic(
                code=cast("DiagnosticCode", str(item["code"])),
                severity=item["severity"],
                path=VaultRelativePath(str(item["path"])) if item.get("path") is not None else None,
                span=_span_from_payload(
                    [
                        item["start_byte"],
                        item["end_byte"],
                        item["start_line"],
                        item["end_line"],
                        item["start_column"],
                        item["end_column"],
                    ]
                )
                if item.get("start_byte") is not None and item.get("end_byte") is not None
                else None,
                subject_ref=str(item["subject_ref"]) if item.get("subject_ref") is not None else None,
            )
            for item in manifest_payload["diagnostics"]
        ),
        coverage=coverage,
        limit_reached=bool(manifest_payload["limit_reached"]),
    )
    return StructuralArtifact(manifest, tree)


def artifact_digest(artifact: StructuralArtifact) -> str:
    encoded = json.dumps(artifact_to_payload(artifact), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
