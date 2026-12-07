"""Grounded L0/L1 retrieval over an immutable snapshot and derived index view.

The orchestrator only reads. It fuses deterministic feeds with reciprocal rank fusion,
re-verifies every row against the frozen note bytes/tree before exposing a citation, and
keeps graph evidence and dense suggestions visibly distinct from verified lexical support.
No generative model, network client or canonical writer is reachable from here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction

from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.retrieval_graph import GraphCandidate, expand_for_search
from knot_base.application.retrieval_snapshot import RetrievalSnapshot
from knot_base.domain.context import ContextBudget, ContextRequest, Utf8ByteEstimateTokenCounter
from knot_base.domain.identity import NoteId, SourceId
from knot_base.domain.records import ByteSpan, EvidenceRef
from knot_base.domain.results import Ok, Result, err, ok
from knot_base.domain.retrieval import (
    RETRIEVAL_SCHEMA_VERSION,
    AdaptiveRetrievalPolicy,
    RetrievalCandidate,
    RetrievalCapabilities,
    RetrievalRequest,
    RetrievalResult,
)
from knot_base.domain.retrieval_index import (
    RRF_K,
    ContextSelection,
    DenseCandidate,
    FeedContribution,
    IndexRow,
    IndexRowHit,
    SearchHit,
    SearchOptions,
    SearchResponse,
    VerifiedCitation,
)
from knot_base.ports import BoundedKnowledgeGraph, RetrievalIndexReader

DEFAULT_POLICY = AdaptiveRetrievalPolicy(max_level="L1_STRUCTURAL")
_GRAPH_KIND_ANNOTATION = "annotated_graph_relation"


@dataclass(frozen=True, slots=True)
class _Grounded:
    row: IndexRow
    candidate: RetrievalCandidate
    citation: VerifiedCitation


def _boundary(raw: bytes, offset: int) -> bool:
    if offset < 0 or offset > len(raw):
        return False
    if offset in {0, len(raw)}:
        return True
    return (raw[offset] & 0xC0) != 0x80


def _ground(view: RetrievalSnapshot, hit: IndexRowHit) -> tuple[_Grounded | None, str | None]:
    row = hit.row
    note = view.note(row.note_id)
    meta = view.meta(row.note_id)
    raw = view.raw(row.note_id)
    tree = view.tree(row.note_id)
    if note is None or meta is None or raw is None or tree is None:
        return None, "missing_note_projection"
    if row.note_hash != note.snapshot_hash:
        return None, "stale_index_row"
    if row.span.end_byte > len(raw) or row.span.end_byte <= row.span.start_byte:
        return None, "stale_index_row"
    if not _boundary(raw, row.span.start_byte) or not _boundary(raw, row.span.end_byte):
        return None, "stale_index_row"
    try:
        node = tree.node(row.node_id)
    except KeyError:
        return None, "stale_index_row"
    if row.span.start_byte < node.span.start_byte or row.span.end_byte > node.span.end_byte:
        return None, "stale_index_row"
    evidence = None
    if row.evidence_id is not None:
        item = view.evidence(row.evidence_id)
        if item is None:
            return None, "missing_evidence"
        if row.origin == "source_original":
            check = view.check(row.evidence_id)
            if check is None or check.state != "current":
                return None, "historical_evidence"
            locator = row.source_locator
            if locator is None:
                return None, "missing_source_locator"
            evidence = EvidenceRef(
                source_id=SourceId(row.evidence_id.value),
                source_hash=locator.snapshot_hash,
                locator=ByteSpan(locator.start_byte, locator.end_byte),
            )
    candidate = RetrievalCandidate(
        note_id=row.note_id,
        note_content_hash=row.note_hash,
        node_id=row.node_id,
        span=row.span,
        result_type=row.result_type,
        score=0.0,
        rank=0,
        path="direct",
        origin=row.origin,
        evidence=evidence,
    )
    citation = VerifiedCitation(
        note_id=row.note_id,
        note_hash=row.note_hash,
        path=meta.path,
        node_id=row.node_id,
        span=row.span,
        heading_path=node.heading_path,
        result_type=row.result_type,
        origin=row.origin,
        evidence=evidence,
        source_locator=row.source_locator,
        attachments=(),
    )
    return _Grounded(row=row, candidate=candidate, citation=citation), None


def _feed_names(
    hits: tuple[IndexRowHit, ...],
    graph_candidates: tuple[GraphCandidate, ...],
    dense_candidates: tuple[DenseCandidate, ...],
) -> tuple[str, ...]:
    feeds = {str(hit.feed) for hit in hits}
    if graph_candidates:
        feeds.add("graph")
    if dense_candidates:
        feeds.add("dense")
    return tuple(sorted(feeds))


def _path_for(feeds: set[str]) -> str:
    if "graph" in feeds:
        return "graph"
    if "dense" in feeds:
        return "semantic" if feeds <= {"dense"} else "hybrid"
    interesting = feeds & {"lexical", "surface", "suffix", "structural"}
    if len(interesting) > 1:
        return "hybrid"
    if interesting == {"structural"}:
        return "structural"
    if not interesting:
        return "direct"
    return "lexical"


def _merge_hits(
    view: RetrievalSnapshot,
    rows: tuple[IndexRowHit, ...],
    *,
    limit: int,
    graph_candidates: tuple[GraphCandidate, ...] = (),
    dense_candidates: tuple[DenseCandidate, ...] = (),
) -> tuple[tuple[SearchHit, ...], tuple[str, ...]]:
    diagnostics: list[str] = []
    grouped: dict[tuple[str, int, int], list[IndexRowHit]] = {}
    grounded: dict[tuple[str, int, int], _Grounded] = {}
    for hit in rows:
        resolved, problem = _ground(view, hit)
        if resolved is None:
            diagnostics.append(problem or "ungrounded_row")
            continue
        key = (hit.row.note_id.value, hit.row.span.start_byte, hit.row.span.end_byte)
        grouped.setdefault(key, []).append(hit)
        grounded[key] = resolved
    dense_by_key = {(item.note_id.value, item.span.start_byte, item.span.end_byte): item for item in dense_candidates}
    scores: dict[tuple[str, int, int], Fraction] = {}
    contributions: dict[tuple[str, int, int], list[FeedContribution]] = {}
    for key, hits in grouped.items():
        feeds = {hit.feed for hit in hits}
        total = Fraction(0)
        items: list[FeedContribution] = []
        for hit in sorted(hits, key=lambda item: (item.feed, item.rank)):
            weight = Fraction(1, 1)
            if hit.feed == "suffix" and feeds & {"lexical", "surface"}:
                continue
            if hit.feed == "suffix":
                weight = Fraction(1, 2)
            total += weight * Fraction(1, RRF_K + hit.rank)
            items.append(
                FeedContribution(
                    feed=hit.feed,
                    rank=hit.rank,
                    weight_numerator=weight.numerator,
                    weight_denominator=weight.denominator,
                )
            )
        if key in dense_by_key:
            # Dense rank is 1-based across the bounded candidate list.
            dense_rank = 1 + sorted(dense_by_key).index(key)
            total += Fraction(1, RRF_K + dense_rank)
            items.append(FeedContribution(feed="dense", rank=dense_rank))
        scores[key] = total
        contributions[key] = items
    exact = {key for key, hits in grouped.items() if any(hit.feed == "identity" for hit in hits)}
    ordered_keys = sorted(
        scores,
        key=lambda key: (
            0 if key in exact else 1,
            -scores[key],
            key[0],
            key[1],
            key[2],
        ),
    )
    served: list[SearchHit] = []
    for rank, key in enumerate(ordered_keys[:limit], start=1):
        item = grounded[key]
        feeds = {hit.feed for hit in grouped[key]}
        if key in dense_by_key:
            feeds.add("dense")
        candidate = RetrievalCandidate(
            note_id=item.candidate.note_id,
            note_content_hash=item.candidate.note_content_hash,
            node_id=item.candidate.node_id,
            span=item.candidate.span,
            result_type=item.candidate.result_type,
            score=float(scores[key]),
            rank=rank,
            path=_path_for(feeds),  # type: ignore[arg-type]
            origin=item.candidate.origin,
            evidence=item.candidate.evidence,
        )
        served.append(SearchHit(candidate=candidate, citation=item.citation, contributions=tuple(contributions[key])))
    if graph_candidates:
        graph_hits: list[SearchHit] = []
        for graph_rank, graph_candidate in enumerate(graph_candidates, start=1):
            note = view.note(graph_candidate.note_id)
            meta = view.meta(graph_candidate.note_id)
            if note is None or meta is None:
                continue
            evidence = None
            if graph_candidate.evidence_id is not None:
                graph_evidence = view.evidence(graph_candidate.evidence_id)
                if graph_evidence is not None and graph_candidate.annotated:
                    diagnostics.append(_GRAPH_KIND_ANNOTATION)
            overlap = any(
                hit.candidate.note_id == graph_candidate.note_id and hit.candidate.span == graph_candidate.span
                for hit in served
            )
            if overlap:
                continue
            candidate = RetrievalCandidate(
                note_id=graph_candidate.note_id,
                note_content_hash=note.snapshot_hash,
                node_id=graph_candidate.node_id,
                span=graph_candidate.span,
                result_type="note",
                score=1.0 / (graph_rank + RRF_K),
                rank=0,
                path="graph",
                origin="canonical_note",
                evidence=evidence,
            )
            citation = VerifiedCitation(
                note_id=graph_candidate.note_id,
                note_hash=note.snapshot_hash,
                path=meta.path,
                node_id=graph_candidate.node_id,
                span=graph_candidate.span,
                heading_path=(),
                result_type="note",
                origin="canonical_note",
                evidence=evidence,
            )
            graph_hits.append(
                SearchHit(
                    candidate=candidate,
                    citation=citation,
                    contributions=(FeedContribution(feed="graph", rank=graph_rank),),
                )
            )
        if graph_hits:
            base = list(served)
            merged = sorted(
                [*base, *graph_hits],
                key=lambda hit: (
                    0 if hit.candidate.path != "graph" else 1,
                    hit.candidate.note_id.value,
                    hit.candidate.span.start_byte,
                ),
            )[:limit]
            served = [
                SearchHit(
                    candidate=RetrievalCandidate(
                        note_id=hit.candidate.note_id,
                        note_content_hash=hit.candidate.note_content_hash,
                        node_id=hit.candidate.node_id,
                        span=hit.candidate.span,
                        result_type=hit.candidate.result_type,
                        score=hit.candidate.score,
                        rank=rank,
                        path=hit.candidate.path,
                        origin=hit.candidate.origin,
                        evidence=hit.candidate.evidence,
                    ),
                    citation=hit.citation,
                    contributions=hit.contributions,
                )
                for rank, hit in enumerate(merged, start=1)
            ]
    return tuple(served), tuple(sorted(set(diagnostics)))


DenseSource = Callable[[SearchOptions], Result[tuple[DenseCandidate, ...]]]


class RetrievalQueries:
    """HHKR facade for one immutable retrieval snapshot."""

    def __init__(
        self,
        view: RetrievalSnapshot,
        index: RetrievalIndexReader | None,
        *,
        graph: BoundedKnowledgeGraph | None = None,
        context: BudgetedContextBuilder | None = None,
        dense: DenseSource | None = None,
        policy: AdaptiveRetrievalPolicy = DEFAULT_POLICY,
    ) -> None:
        self._view = view
        self._index = index
        self._graph = graph
        self._context = context if context is not None else BudgetedContextBuilder(view)
        self._dense = dense
        self._policy = policy

    def retrieve(self, request: RetrievalRequest) -> Result[RetrievalResult]:
        options = SearchOptions(query=request.query, limit=request.limit, level=request.level)
        response = self.search(request, options)
        if not isinstance(response, Ok):
            return response
        return ok(response.value.result)

    def search(self, request: RetrievalRequest, options: SearchOptions) -> Result[SearchResponse]:
        if request.at != self._view.revision:
            return err("STALE_REVISION")
        if options.query != request.query:
            return err("INVALID_ARGUMENT")
        diagnostics: list[str] = []
        capabilities = RetrievalCapabilities(
            llm_available=False,
            semantic_index_available=self._dense is not None,
        )
        effective = request.level
        if request.level in {"L2_REASONING", "L3_DEEP"}:
            effective = "L1_STRUCTURAL" if self._policy.supports("L1_STRUCTURAL", capabilities) else "L0_DIRECT"
            diagnostics.append("LEVEL_UNAVAILABLE")
        elif not self._policy.supports(request.level, capabilities):
            effective = "L0_DIRECT"
            diagnostics.append("LEVEL_UNAVAILABLE")
        graph_requested = options.graph and effective != "L0_DIRECT"
        if options.graph and effective == "L0_DIRECT":
            diagnostics.append("GRAPH_LEVEL_UNAVAILABLE")
        if self._index is None:
            return err("NOT_FOUND")
        generation = self._index.generation()
        if not isinstance(generation, Ok):
            return generation
        if generation.value != self._view.generation:
            return err("STALE_REVISION")
        rows = self._index.search(self._view.generation, options)
        if not isinstance(rows, Ok):
            return rows
        index_hits = rows.value
        if options.origin is not None:
            if options.origin not in {meta.note_id for meta in self._view.notes}:
                return err("INVALID_ARGUMENT")
            allowed = self._view.linked_notes(options.origin)
            index_hits = tuple(hit for hit in index_hits if hit.row.note_id in allowed)
        dense_candidates: tuple[DenseCandidate, ...] = ()
        exploratory: tuple[RetrievalCandidate, ...] = ()
        if options.dense == "local":
            if self._dense is None:
                diagnostics.append("SEMANTIC_UNAVAILABLE")
            else:
                dense_result = self._dense(options)
                if isinstance(dense_result, Ok):
                    indexed_notes = {hit.row.note_id for hit in index_hits}
                    dense_candidates = tuple(item for item in dense_result.value if item.note_id in indexed_notes)
                    dense_only = tuple(item for item in dense_result.value if item.note_id not in indexed_notes)
                    if dense_only:
                        diagnostics.append("DENSE_EXPLORATORY_ONLY")
                        exploratory = tuple(
                            RetrievalCandidate(
                                note_id=item.note_id,
                                note_content_hash=item.note_hash,
                                node_id=item.node_id,
                                span=item.span,
                                result_type="block",
                                score=item.score,
                                rank=rank,
                                path="semantic",
                                origin="derived_index",
                            )
                            for rank, item in enumerate(dense_only, start=1)
                        )
                else:
                    diagnostics.append("SEMANTIC_UNAVAILABLE")
        graph_candidates: tuple[GraphCandidate, ...] = ()
        if graph_requested and self._graph is not None:
            base = _merge_hits(self._view, index_hits, limit=options.limit)
            seeds: list[NoteId] = []
            for hit in base[0]:
                if hit.candidate.note_id not in seeds:
                    seeds.append(hit.candidate.note_id)
            expanded, page = expand_for_search(self._view, self._graph, tuple(seeds), self._view.revision)
            graph_candidates = expanded
            if page is not None and page.partial:
                diagnostics.append(f"GRAPH_{page.reason.upper()}")
        served, merge_diagnostics = _merge_hits(
            self._view,
            index_hits,
            limit=options.limit,
            graph_candidates=graph_candidates,
            dense_candidates=dense_candidates,
        )
        diagnostics.extend(merge_diagnostics)
        if not served:
            result = RetrievalResult(
                schema_version=RETRIEVAL_SCHEMA_VERSION,
                query=request.query,
                at=self._view.revision,
                level=effective,
                candidates=(),
                abstained=True,
                diagnostics=tuple(sorted(set(diagnostics) | {"NO_EVIDENCE"})),
            )
            return ok(
                SearchResponse(
                    schema_version=RETRIEVAL_SCHEMA_VERSION,
                    revision=self._view.revision,
                    generation=self._view.generation,
                    requested_level=request.level,
                    effective_level=effective,
                    result=result,
                    hits=(),
                    exploratory=exploratory,
                    context=None,
                    feeds=_feed_names(index_hits, graph_candidates, dense_candidates),
                    partial=self._view.coverage.partial,
                    diagnostics=tuple(sorted(set(diagnostics))),
                )
            )
        result = RetrievalResult(
            schema_version=RETRIEVAL_SCHEMA_VERSION,
            query=request.query,
            at=self._view.revision,
            level=effective,
            candidates=tuple(hit.candidate for hit in served),
            abstained=False,
            diagnostics=tuple(sorted(set(diagnostics))),
        )
        context: ContextSelection | None = None
        if effective == "L1_STRUCTURAL" and options.context_enabled:
            assert options.context_tokens is not None
            budget = ContextBudget(
                max_tokens=options.context_tokens,
                max_bytes=options.context_bytes,
                max_characters=options.context_characters,
                tokenizer=Utf8ByteEstimateTokenCounter(),
            )
            assembled = self._context.build_checked(
                ContextRequest(
                    query=request.query,
                    at=self._view.revision,
                    level=effective,
                    candidates=result.candidates,
                    budget=budget,
                ),
                self._view,
            )
            if isinstance(assembled, Ok):
                context = assembled.value
            else:
                diagnostics.append(assembled.error.code)
        elif effective == "L1_STRUCTURAL":
            diagnostics.append("CONTEXT_DISABLED")
        return ok(
            SearchResponse(
                schema_version=RETRIEVAL_SCHEMA_VERSION,
                revision=self._view.revision,
                generation=self._view.generation,
                requested_level=request.level,
                effective_level=effective,
                result=result,
                hits=served,
                exploratory=exploratory,
                context=context,
                feeds=_feed_names(index_hits, graph_candidates, dense_candidates),
                partial=self._view.coverage.partial,
                diagnostics=tuple(sorted(set(diagnostics))),
            )
        )


__all__ = ["DenseSource", "RetrievalQueries"]
