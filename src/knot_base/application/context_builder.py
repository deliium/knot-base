"""Strictly budgeted, cited context assembly.

Context is presentation data over an immutable retrieval view. Focal ranked snippets are
kept first; ancestor contributions are heading lines only (never a whole enclosing
section); graph evidence gets a separate quarter budget. Every admission is measured on
the entire prospective rendered buffer because tokenizer counts are not additive.
"""

from __future__ import annotations

from dataclasses import dataclass

from knot_base.application.retrieval_snapshot import RetrievalSnapshot
from knot_base.domain.context import (
    CONTEXT_SCHEMA_VERSION,
    ContextBudget,
    ContextBundle,
    ContextRequest,
    ContextSegment,
    spans_overlap,
)
from knot_base.domain.identity import NoteId, StructuralNodeId
from knot_base.domain.provenance import SourceAnchor
from knot_base.domain.results import Ok, Result, err, ok
from knot_base.domain.retrieval import RetrievalCandidate
from knot_base.domain.retrieval_index import (
    ContextSelection,
    SelectionRecord,
    SourceLocator,
    VerifiedCitation,
)
from knot_base.domain.structure import DocumentTree, SourceSpan, StructuralNode

MAX_FOCAL = 10
MAX_ANCESTORS = 3
MAX_RENDERED_BYTES = 256 * 1024
MAX_PROPOSALS = 80
_OPAQUE_BLOCKS = frozenset({"table", "code", "formula", "image", "diagram", "attachment"})


class _CounterFailure(Exception):
    """A configured tokenizer returned an unusable count."""


def _measure(budget: ContextBudget, text: str) -> tuple[int, int, int]:
    tokens = budget.tokenizer.count(text)
    if type(tokens) is not int or tokens < 0:
        raise _CounterFailure
    return tokens, len(text.encode("utf-8")), len(text)


@dataclass(frozen=True, slots=True)
class _Proposal:
    candidate: RetrievalCandidate
    text: str
    span: SourceSpan
    node: StructuralNode
    reason: str
    ancestors: tuple[StructuralNode, ...] = ()


def _valid_boundary(raw: bytes, offset: int) -> bool:
    if offset < 0 or offset > len(raw):
        return False
    if offset == 0 or offset == len(raw):
        return True
    return (raw[offset] & 0xC0) != 0x80


def _slice(view: RetrievalSnapshot, note_id: NoteId, span: SourceSpan) -> str | None:
    raw = view.raw(note_id)
    note = view.note(note_id)
    if raw is None or note is None:
        return None
    if span.end_byte > len(raw) or span.end_byte <= span.start_byte:
        return None
    if not _valid_boundary(raw, span.start_byte) or not _valid_boundary(raw, span.end_byte):
        return None
    from knot_base.domain.identity import ContentHash

    if ContentHash.of_bytes(raw) != note.snapshot_hash:
        return None
    try:
        return raw[span.start_byte : span.end_byte].decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None


def _heading_line(raw: bytes, node: StructuralNode) -> tuple[SourceSpan, str] | None:
    if node.span.end_byte > len(raw):
        return None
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
    from knot_base.domain.markdown import LineIndex

    span = LineIndex(raw).span(start, end)
    try:
        text = raw[span.start_byte : span.end_byte].decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError:
        return None
    if not text:
        return None
    return span, text


def _ancestors(tree: DocumentTree, node: StructuralNode, limit: int) -> tuple[StructuralNode, ...]:
    found: list[StructuralNode] = []
    current = node
    while current.parent_id is not None and len(found) < limit:
        try:
            parent = tree.node(current.parent_id)
        except KeyError:
            break
        if parent.node_type == "section":
            found.append(parent)
        current = parent
    found.reverse()
    return tuple(found)


def _citation(
    view: RetrievalSnapshot,
    candidate: RetrievalCandidate,
    *,
    node_id: StructuralNodeId | None = None,
    span: SourceSpan | None = None,
    result_type: str | None = None,
) -> VerifiedCitation:
    note = view.note(candidate.note_id)
    meta = view.meta(candidate.note_id)
    if note is None or meta is None:
        raise ValueError("citation note is missing from the frozen view")
    evidence = None
    if candidate.evidence is not None:
        try:
            from knot_base.domain.knowledge import EvidenceId

            evidence = view.evidence(EvidenceId.parse(candidate.evidence.source_id))
        except ValueError:
            evidence = None
    attachments = evidence.attachments if evidence is not None else ()
    locator = None
    if evidence is not None and isinstance(evidence.anchor, SourceAnchor):
        locator = SourceLocator(
            source_id=str(evidence.anchor.source_id),
            snapshot_hash=evidence.anchor.snapshot_hash,
            start_byte=evidence.anchor.byte_span.start,
            end_byte=evidence.anchor.byte_span.end,
        )
    tree = view.tree(candidate.note_id)
    resolved_node = node_id if node_id is not None else candidate.node_id
    heading_path = tree.node(resolved_node).heading_path if tree is not None else ()
    return VerifiedCitation(
        note_id=candidate.note_id,
        note_hash=note.snapshot_hash,
        path=meta.path,
        node_id=resolved_node,
        span=span if span is not None else candidate.span,
        heading_path=heading_path,
        result_type=result_type or candidate.result_type,  # type: ignore[arg-type]
        origin=candidate.origin,
        evidence=candidate.evidence,
        source_locator=locator,
        attachments=tuple(sorted(attachments)),
    )


def _node_for(view: RetrievalSnapshot, candidate: RetrievalCandidate) -> StructuralNode | None:
    tree = view.tree(candidate.note_id)
    if tree is None:
        return None
    try:
        return tree.node(candidate.node_id)
    except KeyError:
        return None


def _trim_lines(text: str, budget: ContextBudget, prefix: str, available_bytes: int) -> str | None:
    """Trim to complete in-bounds lines that still fit the rendered budget."""

    lines = text.splitlines(keepends=True)
    kept: list[str] = []
    for line in lines:
        candidate = "".join([*kept, line])
        if not candidate.strip():
            continue
        if _measure(budget, prefix + candidate)[0] > budget.available_tokens:
            break
        if len((prefix + candidate).encode("utf-8")) > available_bytes:
            break
        if len(prefix + candidate) > budget.max_characters:
            break
        kept.append(line)
    if not kept:
        return None
    return "".join(kept)


class BudgetedContextBuilder:
    """One immutable view, one deterministic renderer, no model calls."""

    def __init__(self, view: RetrievalSnapshot) -> None:
        self._view = view

    def build(self, request: ContextRequest) -> Result[ContextBundle]:
        result = self.build_checked(request, self._view)
        if not isinstance(result, Ok):
            return result
        return ok(result.value.bundle)

    def build_checked(self, request: ContextRequest, view: RetrievalSnapshot) -> Result[ContextSelection]:
        if request.at != view.revision:
            return err("STALE_REVISION")
        try:
            return self._assemble(request, view)
        except _CounterFailure:
            return err("UNAVAILABLE")

    def _assemble(self, request: ContextRequest, view: RetrievalSnapshot) -> Result[ContextSelection]:
        budget = request.budget
        if len(request.candidates) > MAX_PROPOSALS:
            return err("INVALID_ARGUMENT")
        parts: list[str] = []
        segments: list[ContextSegment] = []
        records: list[SelectionRecord] = []
        accepted: list[tuple[NoteId, SourceSpan]] = []

        def measure(prospective: list[str]) -> tuple[int, int, int]:
            return _measure(budget, "\n\n".join(prospective))

        def fits(prospective: list[str]) -> bool:
            tokens, byte_count, character_count = measure(prospective)
            return (
                tokens <= budget.available_tokens
                and byte_count <= budget.max_bytes
                and character_count <= budget.max_characters
            )

        def add(text: str, span: SourceSpan, node: StructuralNode, candidate: RetrievalCandidate, reason: str) -> bool:
            prospective = [*parts, text]
            if not fits(prospective):
                return False
            if len("\n\n".join(prospective).encode("utf-8")) > MAX_RENDERED_BYTES:
                return False
            parts.append(text)
            ordinal = len(segments)
            segments.append(
                ContextSegment(
                    note_id=candidate.note_id,
                    node_id=node.node_id,
                    span=span,
                    text=text,
                    origin=candidate.origin,
                )
            )
            records.append(
                SelectionRecord(
                    ordinal=ordinal,
                    reason=reason,
                    citation=_citation(view, candidate, node_id=node.node_id, span=span),
                )
            )
            accepted.append((candidate.note_id, span))
            return True

        def overlaps(note_id: NoteId, span: SourceSpan) -> bool:
            return any(
                existing_note == note_id and spans_overlap(existing_span, span)
                for existing_note, existing_span in accepted
            )

        focal = [item for item in request.candidates if item.path != "graph"][:MAX_FOCAL]
        for candidate in focal:
            node = _node_for(view, candidate)
            if node is None:
                continue
            text = _slice(view, candidate.note_id, candidate.span)
            if text is None or not text.strip():
                continue
            if overlaps(candidate.note_id, candidate.span):
                continue
            tree = view.tree(candidate.note_id)
            ancestors = _ancestors(tree, node, MAX_ANCESTORS) if tree is not None else ()
            heading_parts: list[tuple[StructuralNode, SourceSpan, str]] = []
            raw = view.raw(candidate.note_id)
            if raw is not None:
                for ancestor in ancestors:
                    line = _heading_line(raw, ancestor)
                    if line is None:
                        continue
                    span, line_text = line
                    if overlaps(candidate.note_id, span):
                        continue
                    heading_parts.append((ancestor, span, line_text))
            proposal = [entry[2] for entry in heading_parts]
            proposal.append(text)
            if not fits(proposal):
                proposal = [text]
                heading_parts = []
            if not fits(proposal):
                if node.block_kind in _OPAQUE_BLOCKS:
                    continue
                prefix = "\n\n".join(parts) + ("\n\n" if parts else "")
                trimmed = _trim_lines(text, budget, prefix, budget.max_bytes)
                if trimmed is None:
                    continue
                proposal = [trimmed] if not heading_parts else [entry[2] for entry in heading_parts] + [trimmed]
                if not fits(proposal):
                    proposal = [trimmed]
                    heading_parts = []
                if not fits(proposal):
                    continue
                # Recompute the span for the trimmed prefix.
                end = candidate.span.start_byte + len(trimmed.encode("utf-8"))
                if not _valid_boundary(view.raw(candidate.note_id) or b"", end):
                    continue
                from knot_base.domain.markdown import LineIndex

                raw_bytes = view.raw(candidate.note_id)
                if raw_bytes is None:
                    continue
                span = LineIndex(raw_bytes).span(candidate.span.start_byte, end)
                text = trimmed
            else:
                span = candidate.span
            for ancestor, ancestor_span, line_text in heading_parts:
                add(line_text, ancestor_span, ancestor, candidate, "ancestor_heading")
            add(text, span, node, candidate, "focal")

        graph = [item for item in request.candidates if item.path == "graph"][:8]
        graph_token_budget = budget.available_tokens // 4
        graph_tokens = 0
        for candidate in graph:
            node = _node_for(view, candidate)
            if node is None:
                continue
            if overlaps(candidate.note_id, candidate.span):
                continue
            text = _slice(view, candidate.note_id, candidate.span)
            if text is None or not text.strip():
                continue
            tokens = budget.measure(text)[0]
            if graph_tokens + tokens > graph_token_budget:
                continue
            if add(text, candidate.span, node, candidate, "graph_evidence"):
                graph_tokens += tokens

        rendered = "\n\n".join(parts)
        if not parts:
            bundle = ContextBundle(
                schema_version=CONTEXT_SCHEMA_VERSION,
                budget=budget,
                segments=(),
                used_tokens=0,
                used_bytes=0,
                used_characters=0,
                abstained=True,
                diagnostics=("BUDGET_EXHAUSTED",),
            )
            return ok(ContextSelection(bundle=bundle, rendered="", records=()))
        tokens, byte_count, character_count = budget.measure(rendered)
        bundle = ContextBundle(
            schema_version=CONTEXT_SCHEMA_VERSION,
            budget=budget,
            segments=tuple(segments),
            used_tokens=tokens,
            used_bytes=byte_count,
            used_characters=character_count,
        )
        return ok(ContextSelection(bundle=bundle, rendered=rendered, records=tuple(records)))


__all__ = ["MAX_ANCESTORS", "MAX_FOCAL", "BudgetedContextBuilder"]
