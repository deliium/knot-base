"""Read-only graph expansion for retrieval.

Only confirmed typed relations enter adjacency. The expansion reports truncation and
never turns a similarity or candidate relation into evidence. A relation's evidence is
usable as a current snippet only when its note anchor still validates against the frozen
view; historical evidence may explain a path but never claims to be current support.
"""

from __future__ import annotations

from dataclasses import dataclass

from knot_base.application.retrieval_snapshot import RetrievalSnapshot
from knot_base.domain.identity import NoteId, Revision, StructuralNodeId
from knot_base.domain.knowledge import (
    ClaimEndpoint,
    Endpoint,
    EvidenceId,
    NoteEndpoint,
    RelationId,
    RelationKind,
)
from knot_base.domain.knowledge_graph import ExpansionPage, GraphQuery, PathResult
from knot_base.domain.provenance import NoteAnchor
from knot_base.domain.results import Ok, Result
from knot_base.domain.structure import SourceSpan
from knot_base.ports import BoundedKnowledgeGraph

SEARCH_GRAPH_KINDS: tuple[RelationKind, ...] = (
    "references",
    "supports",
    "depends_on",
    "part_of",
    "derived_from",
)
ANNOTATED_GRAPH_KINDS: frozenset[str] = frozenset({"contradicts", "supersedes"})
SEARCH_SEEDS = 5
SEARCH_MAX_DEPTH = 2
SEARCH_MAX_DEGREE = 24
SEARCH_MAX_EDGES = 100
SEARCH_MAX_NODES = 32
SEARCH_GRAPH_CONTEXT_LIMIT = 8


@dataclass(frozen=True, slots=True)
class GraphCandidate:
    note_id: NoteId
    node_id: StructuralNodeId
    span: SourceSpan
    relation_id: RelationId
    kind: str
    direction: str
    hop: int
    seed_rank: int
    evidence_id: EvidenceId | None
    annotated: bool


def search_graph_query(at: Revision, kinds: tuple[RelationKind, ...] = SEARCH_GRAPH_KINDS) -> GraphQuery:
    return GraphQuery(
        at=at,
        kinds=kinds,
        direction="out",
        max_depth=SEARCH_MAX_DEPTH,
        max_nodes=SEARCH_MAX_NODES,
        max_edges=SEARCH_MAX_EDGES,
        max_degree=SEARCH_MAX_DEGREE,
    )


def _anchor_for(
    snapshot: RetrievalSnapshot,
    note_id: NoteId,
    evidence_ids: tuple[EvidenceId, ...],
) -> tuple[StructuralNodeId, SourceSpan, EvidenceId | None]:
    """Prefer current validated relation evidence anchored in the target note."""

    tree = snapshot.tree(note_id)
    for evidence_id in evidence_ids:
        item = snapshot.evidence(evidence_id)
        if item is None or not isinstance(item.anchor, NoteAnchor):
            continue
        if item.anchor.note_id != note_id:
            continue
        check = snapshot.check(evidence_id)
        if check is None or check.state != "current":
            continue
        if tree is None:
            continue
        try:
            tree.node(item.anchor.node_id)
        except KeyError:
            continue
        return item.anchor.node_id, item.anchor.span, evidence_id
    if tree is None:
        empty = SourceSpan(0, 1, 1, 1, 0, 1)
        return StructuralNodeId(f"note:{note_id.value}"), empty, None
    node = next((candidate for candidate in tree.nodes if candidate.node_type == "block"), None)
    if node is None:
        node = tree.node(tree.root_id)
    return node.node_id, node.span, None


def expand_for_search(
    snapshot: RetrievalSnapshot,
    graph: BoundedKnowledgeGraph | None,
    seeds: tuple[NoteId, ...],
    at: Revision,
) -> tuple[tuple[GraphCandidate, ...], ExpansionPage | None]:
    """Expand at most five seeds under one shared budget; annotate contradictions."""

    if graph is None or not seeds:
        return (), None
    query = search_graph_query(at)
    candidates: dict[tuple[str, str, str, int], GraphCandidate] = {}
    aggregate: ExpansionPage | None = None
    for seed_rank, note_id in enumerate(seeds[:SEARCH_SEEDS], start=1):
        endpoint = NoteEndpoint("note", note_id)
        outcome = graph.expand_bounded(endpoint, query)
        if not isinstance(outcome, Ok):
            return (), aggregate
        page = outcome.value
        if aggregate is None:
            aggregate = page
        elif page.partial:
            aggregate = ExpansionPage(
                aggregate.nodes,
                aggregate.edges_examined + page.edges_examined,
                True,
                page.reason,
            )
        else:
            aggregate = ExpansionPage(
                (*aggregate.nodes, *page.nodes),
                aggregate.edges_examined + page.edges_examined,
                aggregate.partial,
                aggregate.reason,
            )
        for item in page.nodes:
            if item.depth == 0 or item.relation_id is None or isinstance(item.endpoint, ClaimEndpoint):
                continue
            relation = next(
                (rel for rel in snapshot.knowledge.confirmed_relations() if rel.id == item.relation_id),
                None,
            )
            if relation is None:
                continue
            node_id, span, evidence_id = _anchor_for(
                snapshot,
                item.endpoint.id,
                relation.evidence_ids,
            )
            key = (relation.id.value, item.endpoint.id.value, f"{span.start_byte}:{span.end_byte}", seed_rank)
            candidates[key] = GraphCandidate(
                note_id=item.endpoint.id,
                node_id=node_id,
                span=span,
                relation_id=relation.id,
                kind=relation.kind,
                direction=item.direction or "forward",
                hop=item.depth,
                seed_rank=seed_rank,
                evidence_id=evidence_id,
                annotated=relation.kind in ANNOTATED_GRAPH_KINDS,
            )
    ordered = tuple(
        sorted(
            candidates.values(),
            key=lambda candidate: (
                candidate.hop,
                candidate.seed_rank,
                candidate.note_id.value,
                candidate.relation_id.value,
            ),
        )
    )
    return ordered, aggregate


def bounded_path(
    graph: BoundedKnowledgeGraph,
    source: Endpoint,
    target: Endpoint,
    at: Revision,
    *,
    kinds: tuple[RelationKind, ...] = (),
    direction: str = "out",
    max_depth: int = 4,
    max_nodes: int = 128,
    max_edges: int = 512,
    max_degree: int = 64,
    as_of: str | None = None,
) -> Result[PathResult]:
    query = GraphQuery(
        at=at,
        kinds=kinds,
        direction=direction,  # type: ignore[arg-type]
        max_depth=max_depth,
        max_nodes=max_nodes,
        max_edges=max_edges,
        max_degree=max_degree,
        as_of=as_of,
    )
    return graph.path(source, target, query)


__all__ = [
    "ANNOTATED_GRAPH_KINDS",
    "SEARCH_GRAPH_CONTEXT_LIMIT",
    "SEARCH_GRAPH_KINDS",
    "GraphCandidate",
    "bounded_path",
    "expand_for_search",
    "search_graph_query",
]
