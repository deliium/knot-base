from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from knot_base.adapters.knowledge_graph import InMemoryKnowledgeGraph
from knot_base.domain.identity import NoteId, Revision
from knot_base.domain.knowledge import EvidenceId, NoteEndpoint, Publication, Relation, RelationId, TemporalContext
from knot_base.domain.knowledge_graph import GraphQuery

REV = Revision("bounded-revision")
E1 = EvidenceId.parse("30000000-0000-4000-8000-000000000001")
NODES = tuple(NoteId.parse(f"20000000-0000-4000-8000-{index + 1:012d}") for index in range(5))


def note(index: int) -> NoteEndpoint:
    return NoteEndpoint("note", NODES[index])


def edge(identifier: int, source: int, target: int, kind: str = "references") -> Relation:
    return Relation(
        id=RelationId.parse(f"40000000-0000-4000-8000-{identifier:012d}"),
        source=note(source),
        target=note(target),
        kind=kind,  # type: ignore[arg-type]
        status="verified",
        epistemic_status="asserted",
        evidence_ids=(E1,),
        temporal=TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        publication=Publication("unreviewed"),
    )


BASE = (
    edge(1, 0, 1),
    edge(2, 1, 2),
    edge(3, 2, 3),
    edge(4, 0, 4),
    edge(5, 4, 3),
    edge(6, 2, 0, "similar_to"),
)


@st.composite
def graph_order(draw: st.DrawFn) -> tuple[Relation, ...]:
    return tuple(draw(st.permutations(BASE)))


@st.composite
def bounded_query(draw: st.DrawFn) -> GraphQuery:
    return GraphQuery(
        at=REV,
        direction=draw(st.sampled_from(["out", "in", "both"])),
        max_depth=draw(st.integers(min_value=0, max_value=4)),
        max_nodes=draw(st.integers(min_value=1, max_value=5)),
        max_edges=draw(st.integers(min_value=1, max_value=8)),
    )


@given(graph_order())
def test_graph_construction_is_insertion_order_independent(relations: tuple[Relation, ...]) -> None:
    first = InMemoryKnowledgeGraph(REV, relations)
    second = InMemoryKnowledgeGraph(REV, tuple(reversed(relations)))
    for index in range(len(NODES)):
        for direction in ("out", "in", "both"):
            query = GraphQuery(at=REV, direction=direction)  # type: ignore[arg-type]
            assert first.neighbors(note(index), query).value == second.neighbors(note(index), query).value


@given(graph_order(), bounded_query(), st.integers(min_value=0, max_value=4), st.integers(min_value=0, max_value=4))
def test_path_bounds_and_soundness(
    relations: tuple[Relation, ...],
    query: GraphQuery,
    source_index: int,
    target_index: int,
) -> None:
    graph = InMemoryKnowledgeGraph(REV, relations)
    result = graph.path(note(source_index), note(target_index), query).value
    assert result.state in {"found", "no_path", "budget_exhausted", "incomplete_snapshot"}
    assert result.scanned_edges <= query.max_edges
    assert result.visited_nodes <= query.max_nodes
    assert len(result.steps) <= query.max_depth
    if result.state == "found":
        if source_index != target_index:
            assert result.steps
            assert result.steps[0].source == note(source_index)
            assert result.steps[-1].target == note(target_index)
            for left, right in zip(result.steps, result.steps[1:], strict=False):
                assert left.target == right.source
            assert len({step.relation_id for step in result.steps}) == len(result.steps)
    else:
        assert result.steps == ()


@given(graph_order(), bounded_query())
def test_every_explained_step_exists_in_the_snapshot(relations: tuple[Relation, ...], query: GraphQuery) -> None:
    graph = InMemoryKnowledgeGraph(REV, relations)
    by_id = {item.id: item for item in relations}
    for target_index in range(len(NODES)):
        result = graph.path(note(0), note(target_index), query).value
        for step in result.steps:
            relation = by_id[step.relation_id]
            assert step.kind == relation.kind
            assert {step.source, step.target} == {relation.source, relation.target}
            assert step.evidence_ids == relation.evidence_ids


@given(graph_order())
def test_zero_depth_only_finds_the_origin(relations: tuple[Relation, ...]) -> None:
    graph = InMemoryKnowledgeGraph(REV, relations)
    for index in range(len(NODES)):
        zero = graph.path(note(index), note(index), GraphQuery(at=REV, max_depth=0)).value
        assert zero.state == "found"
        missed = graph.path(note(index), note((index + 1) % len(NODES)), GraphQuery(at=REV, max_depth=0)).value
        assert missed.state in {"no_path", "budget_exhausted"}


@given(graph_order())
def test_budget_exhaustion_is_not_a_fabricated_path(relations: tuple[Relation, ...]) -> None:
    graph = InMemoryKnowledgeGraph(REV, relations)
    result = graph.path(note(0), note(3), GraphQuery(at=REV, max_depth=3, max_edges=1)).value
    if result.state == "budget_exhausted":
        assert result.partial
        assert result.steps == ()
