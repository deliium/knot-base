"""Freeze one coherent retrieval view from an already validated knowledge snapshot.

The view reuses v1-02's Markdown IR/trees, v1-03's notes, evidence and confirmed graph
input, and the inventory's observed asset digests. It derives structural search units but
never re-parses a document, never writes, and never treats a portable record as approval.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import cast

from knot_base.application.knowledge_snapshot import KnowledgeSnapshot
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.identity import ContentHash, NoteId, Revision, VaultRelativePath
from knot_base.domain.knowledge import EvidenceId, Note
from knot_base.domain.links import resolve_links
from knot_base.domain.markdown import LineIndex
from knot_base.domain.provenance import (
    Evidence,
    EvidenceCheck,
    NoteAnchor,
    SourceAnchor,
    validate_evidence,
)
from knot_base.domain.results import Result, err, ok
from knot_base.domain.retrieval_index import (
    INDEX_FORMAT_VERSION,
    MAX_UNIT_BYTES,
    RETRIEVAL_INDEX_SCHEMA_VERSION,
    SEGMENTATION_VERSION,
    IndexCoverage,
    SearchUnit,
    SourceLocator,
)
from knot_base.domain.search_tokens import TOKENIZER_VERSION
from knot_base.domain.structure import DocumentTree, SourceSpan, StructuralNode

MAX_INDEXED_ORIGINAL_BYTES = 4 * 1024
_MAX_TAGS = 64
_INCOMPLETE_CODES = {
    "parse_limit_reached",
    "protected_block_too_large",
    "oversized_paragraph_split",
    "unclosed_fence",
    "unclosed_math",
    "invalid_utf8_content",
    "tree_digest_mismatch",
}


@dataclass(frozen=True, slots=True)
class NoteMeta:
    note_id: NoteId
    path: VaultRelativePath
    title: str
    aliases: tuple[str, ...]
    tags: tuple[str, ...]
    kind: str
    raw_hash: ContentHash


@dataclass(frozen=True, slots=True)
class ExactCopyPair:
    """A verified mapping-only pairing of independently anchored evidence."""

    note_evidence_id: EvidenceId
    source_evidence_id: EvidenceId
    decision_bound: bool


@dataclass(frozen=True, slots=True)
class RetrievalSnapshot:
    revision: Revision
    generation: str
    knowledge: KnowledgeSnapshot
    notes: tuple[NoteMeta, ...]
    units: tuple[SearchUnit, ...]
    coverage: IndexCoverage
    evidence_checks: tuple[tuple[EvidenceId, EvidenceCheck], ...] = ()
    exact_copies: tuple[ExactCopyPair, ...] = ()
    note_bytes: tuple[tuple[NoteId, bytes], ...] = ()
    trees: tuple[DocumentTree, ...] = ()
    source_bytes: tuple[tuple[str, bytes], ...] = ()
    outbound_links: tuple[tuple[NoteId, tuple[NoteId, ...]], ...] = ()

    def note(self, note_id: NoteId) -> Note | None:
        return self.knowledge.note(note_id)

    def linked_notes(self, origin: NoteId) -> frozenset[NoteId]:
        """Return note targets of resolved outgoing wikilinks from ``origin``."""

        for note_id, targets in self.outbound_links:
            if note_id == origin:
                return frozenset(targets)
        return frozenset()

    def meta(self, note_id: NoteId) -> NoteMeta | None:
        return next((item for item in self.notes if item.note_id == note_id), None)

    def raw(self, note_id: NoteId) -> bytes | None:
        return next((raw for item_id, raw in self.note_bytes if item_id == note_id), None)

    def tree(self, note_id: NoteId) -> DocumentTree | None:
        return next((tree for tree in self.trees if tree.note_id == note_id), None)

    def evidence(self, evidence_id: EvidenceId) -> Evidence | None:
        return self.knowledge.evidence_item(evidence_id)

    def check(self, evidence_id: EvidenceId) -> EvidenceCheck | None:
        return next((check for item_id, check in self.evidence_checks if item_id == evidence_id), None)

    def source_raw(self, source_id: str) -> bytes | None:
        return next((raw for item_id, raw in self.source_bytes if item_id == source_id), None)


def _tags(raw: bytes) -> tuple[str, ...]:
    parsed = parse_frontmatter(raw).frontmatter
    tags: list[str] = []
    for entry in parsed.entries:
        if entry.key not in {"tags", "tag"}:
            continue
        if entry.kind == "sequence":
            for item in entry.items:
                text = str(item).strip()
                if text and text not in tags:
                    tags.append(text)
        elif entry.kind == "scalar":
            text = str(entry.scalar).strip()
            if text and text not in tags:
                tags.append(text)
        if len(tags) >= _MAX_TAGS:
            break
    return tuple(sorted(tags[:_MAX_TAGS]))


def _first_line(raw: bytes, node: StructuralNode) -> SourceSpan:
    """Return a heading-line span inside ``node`` without consuming the whole section."""

    start = node.span.start_byte
    while start < node.span.end_byte and raw[start] in (13, 10):
        start += 1
    if start >= node.span.end_byte:
        start = node.span.start_byte
    end = raw.find(b"\n", start)
    if end < 0 or end >= node.span.end_byte:
        end = min(node.span.end_byte, start + 1)
    else:
        end += 1
    if end <= start:
        end = min(node.span.end_byte, start + 1)
    return LineIndex(raw).span(start, end)


def _decode_slice(raw: bytes, node: StructuralNode) -> str | None:
    length = node.span.end_byte - node.span.start_byte
    if length <= 0 or length > MAX_UNIT_BYTES:
        return None
    try:
        return raw[node.span.start_byte : node.span.end_byte].decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None


def _note_units(note: Note, raw: bytes, tree: DocumentTree, tags: tuple[str, ...]) -> tuple[SearchUnit, ...]:
    units: list[SearchUnit] = []
    nodes = sorted(tree.nodes, key=lambda item: item.span.start_byte)
    anchor = next((node for node in nodes if node.node_type == "section"), nodes[0] if nodes else None)
    if anchor is None:
        return ()
    anchor_span = _first_line(raw, anchor)
    units.append(
        SearchUnit(
            note_id=note.id,
            note_hash=note.snapshot_hash,
            node_id=anchor.node_id,
            span=anchor_span,
            heading_path=anchor.heading_path,
            block_kind="heading",
            fields=(
                ("title", note.title),
                ("aliases", "\n".join(note.aliases)),
                ("path", note.path.value),
                ("metadata", "\n".join((note.kind, *tags))),
            ),
            result_type="note",
        )
    )
    for node in nodes:
        if node.node_type == "section":
            span = _first_line(raw, node)
            heading = node.heading_path[-1] if node.heading_path else ""
            units.append(
                SearchUnit(
                    note_id=note.id,
                    note_hash=note.snapshot_hash,
                    node_id=node.node_id,
                    span=span,
                    heading_path=node.heading_path,
                    block_kind="heading",
                    fields=(("heading", heading), ("metadata", "section"), ("path", note.path.value)),
                    result_type="section",
                )
            )
            continue
        if node.node_type != "block":
            continue
        text = _decode_slice(raw, node)
        if text is None or not text.strip():
            continue
        heading = " / ".join(node.heading_path)
        fields: list[tuple[str, str]] = [("body", text), ("path", note.path.value)]
        if heading:
            fields.append(("heading", heading))
        if node.block_kind in {"table", "image", "diagram"} and node.heading_path:
            fields.append(("caption", node.heading_path[-1]))
        units.append(
            SearchUnit(
                note_id=note.id,
                note_hash=note.snapshot_hash,
                node_id=node.node_id,
                span=node.span,
                heading_path=node.heading_path,
                block_kind=node.block_kind or "raw",
                fields=tuple(fields),
                result_type="block",
            )
        )
    return tuple(units)


def _attachment_hashes(knowledge: KnowledgeSnapshot) -> dict[VaultRelativePath, ContentHash | None]:
    return dict(knowledge.asset_hashes)


def _evidence_checks(knowledge: KnowledgeSnapshot) -> tuple[tuple[EvidenceId, EvidenceCheck], ...]:
    note_raw = dict(knowledge.note_bytes)
    trees = {tree.note_id: tree for tree in knowledge.trees}
    path_by_note = {note.id: note.path for note in knowledge.notes}
    attachments: dict[VaultRelativePath, ContentHash | None] = _attachment_hashes(knowledge)
    source_raw = dict(_source_pairs(knowledge))
    checks: list[tuple[EvidenceId, EvidenceCheck]] = []
    for item in knowledge.evidence:
        anchor = item.anchor
        if isinstance(anchor, SourceAnchor):
            raw = source_raw.get(str(anchor.source_id))
            check = validate_evidence(item, raw, None, attachments)
        else:
            path = path_by_note.get(anchor.note_id)
            raw = note_raw.get(anchor.note_id) if path is not None else None
            tree = trees.get(anchor.note_id)
            check = validate_evidence(item, raw, tree, attachments)
        checks.append((item.id, check))
    return tuple(sorted(checks, key=lambda pair: pair[0]))


def _source_pairs(knowledge: KnowledgeSnapshot) -> tuple[tuple[str, bytes], ...]:
    return knowledge.source_bytes


def _outbound_links(knowledge: KnowledgeSnapshot) -> tuple[tuple[NoteId, tuple[NoteId, ...]], ...]:
    """Project resolved wikilink targets per source note without touching the vault."""

    context = knowledge.link_context
    if context is None:
        return ()
    path_to_note = {path.value: note_id for path, note_id in knowledge.identity_by_path}
    targets: dict[NoteId, set[NoteId]] = {}
    for link in resolve_links(context, knowledge.identity_by_path).resolved:
        if link.target_kind != "note" or link.target_note_id is None:
            continue
        source = path_to_note.get(link.source_path.value)
        if source is None or source == link.target_note_id:
            continue
        targets.setdefault(source, set()).add(link.target_note_id)
    ordered: list[tuple[NoteId, tuple[NoteId, ...]]] = []
    for source in sorted(targets):
        ordered.append((source, tuple(sorted(targets[source]))))
    return tuple(ordered)


def _span_bytes(raw: bytes | None, start: int, end: int) -> bytes | None:
    if raw is None or start < 0 or end <= start or end > len(raw):
        return None
    return raw[start:end]


def _exact_copies(
    knowledge: KnowledgeSnapshot,
    checks: dict[str, EvidenceCheck],
) -> tuple[tuple[ExactCopyPair, ...], tuple[SearchUnit, ...]]:
    """Project only byte-equal, independently validated ``copy`` transformations."""

    evidence_by_id = {item.id.value: item for item in knowledge.evidence}
    note_raw = dict(knowledge.note_bytes)
    trees = {tree.note_id: tree for tree in knowledge.trees}
    source_raw = dict(_source_pairs(knowledge))
    attachments = _attachment_hashes(knowledge)
    pairs: list[ExactCopyPair] = []
    units: list[SearchUnit] = []
    for transformation in knowledge.transformations:
        if transformation.operation != "copy" or len(transformation.inputs) != 1 or len(transformation.outputs) != 1:
            continue
        left = evidence_by_id.get(transformation.inputs[0].value)
        right = evidence_by_id.get(transformation.outputs[0].value)
        if left is None or right is None:
            continue
        note_item: Evidence | None = None
        source_item: Evidence | None = None
        if isinstance(left.anchor, SourceAnchor) and isinstance(right.anchor, NoteAnchor):
            source_item, note_item = left, right
        elif isinstance(left.anchor, NoteAnchor) and isinstance(right.anchor, SourceAnchor):
            note_item, source_item = left, right
        if note_item is None or source_item is None:
            continue
        source_check = checks.get(source_item.id.value)
        note_check = checks.get(note_item.id.value)
        if source_check is None or note_check is None:
            continue
        if source_check.state not in {"current", "historical"} or note_check.state not in {"current", "historical"}:
            continue
        if not note_check.structurally_validated:
            continue
        if source_item.excerpt_hash != note_item.excerpt_hash:
            continue
        source_anchor = cast(SourceAnchor, source_item.anchor)
        note_anchor = cast(NoteAnchor, note_item.anchor)
        source_bytes = source_raw.get(str(source_anchor.source_id))
        left_bytes = _span_bytes(source_bytes, source_anchor.byte_span.start, source_anchor.byte_span.end)
        right_bytes = _span_bytes(
            note_raw.get(note_anchor.note_id),
            note_anchor.span.start_byte,
            note_anchor.span.end_byte,
        )
        if left_bytes is None or right_bytes is None or left_bytes != right_bytes:
            continue
        # Independently re-validate the note anchor with the exact observed assets.
        note_tree = trees.get(note_anchor.note_id)
        recheck = validate_evidence(note_item, note_raw.get(note_anchor.note_id), note_tree, attachments)
        if not recheck.structurally_validated or recheck.state not in {"current", "historical"}:
            continue
        excerpt = left_bytes[:MAX_INDEXED_ORIGINAL_BYTES]
        try:
            text = excerpt.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            continue
        if not text.strip():
            continue
        node = note_tree.node(note_anchor.node_id) if note_tree is not None else None
        if node is None:
            continue
        owner_note = knowledge.note(note_anchor.note_id)
        pairs.append(
            ExactCopyPair(
                note_evidence_id=note_item.id,
                source_evidence_id=source_item.id,
                decision_bound=transformation.decision_id is not None,
            )
        )
        units.append(
            SearchUnit(
                note_id=note_anchor.note_id,
                note_hash=note_anchor.snapshot_hash,
                node_id=note_anchor.node_id,
                span=note_anchor.span,
                heading_path=node.heading_path,
                block_kind="citation",
                fields=(
                    ("body", text),
                    ("metadata", "original-copy"),
                    ("path", owner_note.path.value if owner_note is not None else ""),
                ),
                result_type="evidence",
                origin="source_original",
                evidence_id=source_item.id,
                source_locator=SourceLocator(
                    source_id=str(source_anchor.source_id),
                    snapshot_hash=source_anchor.snapshot_hash,
                    start_byte=source_anchor.byte_span.start,
                    end_byte=min(source_anchor.byte_span.start + len(excerpt), source_anchor.byte_span.end),
                ),
            )
        )
    return tuple(pairs), tuple(units)


def _generation(
    knowledge: KnowledgeSnapshot,
    revision: Revision,
    notes: tuple[NoteMeta, ...],
    coverage: IndexCoverage,
    checks: tuple[tuple[EvidenceId, EvidenceCheck], ...],
) -> str:
    relations = sorted(
        (
            relation.id.value,
            relation.kind,
            relation.source.kind,
            relation.source.id.value,
            relation.target.kind,
            relation.target.id.value,
        )
        for relation in knowledge.confirmed_relations()
    )
    evidence = [(item.value, check.state) for item, check in checks]
    parser_versions = sorted({tree.parser_version for tree in knowledge.trees})
    payload = {
        "schema": RETRIEVAL_INDEX_SCHEMA_VERSION,
        "format": INDEX_FORMAT_VERSION,
        "segmentation": SEGMENTATION_VERSION,
        "tokenizer": TOKENIZER_VERSION,
        "revision": revision,
        "notes": [(note.note_id.value, note.raw_hash.value, note.path.value) for note in notes],
        "coverage": {
            "notes": coverage.notes,
            "units": coverage.units,
            "omitted_notes": [item.value for item in coverage.omitted_notes],
            "omitted_units": coverage.omitted_units,
            "reasons": list(coverage.reasons),
            "complete": coverage.complete,
        },
        "evidence": evidence,
        "relations": relations,
        "parsers": parser_versions,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(b"knot-base:retrieval-generation:v1\x00" + encoded).hexdigest()


def build_retrieval_snapshot(knowledge: KnowledgeSnapshot) -> Result[RetrievalSnapshot]:
    """Freeze a read model; requires the opt-in raw/tree projection from the loader."""

    if not knowledge.retrieval_ready:
        return err("INVALID_ARGUMENT")
    revision = Revision(knowledge.revision.value)
    metas: list[NoteMeta] = []
    units: list[SearchUnit] = []
    omitted: list[NoteId] = []
    reasons: set[str] = set()
    for note in knowledge.notes:
        raw = next((payload for item_id, payload in knowledge.note_bytes if item_id == note.id), None)
        tree = next((item for item in knowledge.trees if item.note_id == note.id), None)
        if raw is None or tree is None:
            omitted.append(note.id)
            reasons.add("missing_note_projection")
            continue
        tags = _tags(raw)
        metas.append(
            NoteMeta(
                note_id=note.id,
                path=note.path,
                title=note.title,
                aliases=note.aliases,
                tags=tags,
                kind=note.kind,
                raw_hash=note.snapshot_hash,
            )
        )
        derived = _note_units(note, raw, tree, tags)
        if not derived:
            omitted.append(note.id)
            reasons.add("empty_indexable_document")
            continue
        units.extend(derived)
    checks = _evidence_checks(knowledge)
    check_map = {item.value: check for item, check in checks}
    copies, original_units = _exact_copies(knowledge, check_map)
    units.extend(original_units)
    for diagnostic in knowledge.diagnostics:
        if diagnostic.code in _INCOMPLETE_CODES:
            reasons.add(diagnostic.code)
    if not knowledge.complete:
        reasons.add("partial_snapshot")
    coverage = IndexCoverage(
        notes=len(metas),
        units=len(units),
        omitted_notes=tuple(sorted(omitted)),
        omitted_units=0,
        reasons=tuple(sorted(reasons)),
        complete=knowledge.complete and not omitted and not reasons,
    )
    ordered_units = tuple(
        sorted(units, key=lambda unit: (unit.note_id.value, unit.span.start_byte, unit.span.end_byte, unit.result_type))
    )
    if len(ordered_units) > 100_000:
        return err("INVALID_ARGUMENT")
    generation = _generation(knowledge, revision, tuple(metas), coverage, checks)
    return ok(
        RetrievalSnapshot(
            revision=revision,
            generation=generation,
            knowledge=knowledge,
            notes=tuple(metas),
            units=ordered_units,
            coverage=coverage,
            evidence_checks=checks,
            exact_copies=copies,
            note_bytes=knowledge.note_bytes,
            trees=knowledge.trees,
            source_bytes=_source_pairs(knowledge),
            outbound_links=_outbound_links(knowledge),
        )
    )


__all__ = [
    "MAX_INDEXED_ORIGINAL_BYTES",
    "ExactCopyPair",
    "NoteMeta",
    "RetrievalSnapshot",
    "build_retrieval_snapshot",
]
