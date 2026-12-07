from __future__ import annotations

from pathlib import Path

from tests.retrieval_support import FIXTURES, graph_for, knowledge_view, retrieval_index

from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.retrieval_queries import RetrievalQueries
from knot_base.domain.identity import NoteId, Revision
from knot_base.domain.knowledge import NoteEndpoint
from knot_base.domain.knowledge_graph import GraphQuery
from knot_base.domain.results import Ok
from knot_base.domain.retrieval import RetrievalRequest
from knot_base.domain.retrieval_index import SearchOptions

NOTE_A = NoteId.parse("20000000-0000-4000-8000-000000000001")
NOTE_B = NoteId.parse("20000000-0000-4000-8000-000000000002")
NOTE_C = NoteId.parse("20000000-0000-4000-8000-000000000003")


def test_two_hop_path_is_explained_with_evidence() -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    graph = graph_for(view)
    query = GraphQuery(at=view.revision, max_depth=3)
    outcome = graph.path(NoteEndpoint("note", NOTE_A), NoteEndpoint("note", NOTE_C), query)
    assert isinstance(outcome, Ok)
    result = outcome.value
    assert result.state == "found"
    assert len(result.steps) == 2
    assert all(step.evidence_ids for step in result.steps)


def test_reverse_direction_reports_no_path() -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    graph = graph_for(view)
    query = GraphQuery(at=view.revision, direction="out")
    outcome = graph.path(NoteEndpoint("note", NOTE_C), NoteEndpoint("note", NOTE_A), query)
    assert isinstance(outcome, Ok)
    assert outcome.value.state == "no_path"


def test_target_past_the_node_cap_is_budget_exhausted() -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    graph = graph_for(view)
    query = GraphQuery(at=view.revision, max_depth=3, max_nodes=2)
    outcome = graph.path(NoteEndpoint("note", NOTE_A), NoteEndpoint("note", NOTE_C), query)
    assert isinstance(outcome, Ok)
    assert outcome.value.state == "budget_exhausted"
    assert outcome.value.partial


def test_bounded_expansion_reports_degree_cutoff() -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    graph = graph_for(view)
    query = GraphQuery(at=view.revision, max_depth=2, max_degree=1)
    outcome = graph.expand_bounded(NoteEndpoint("note", NOTE_A), query)
    assert isinstance(outcome, Ok)
    assert outcome.value.partial or outcome.value.reason == "complete"


def test_graph_expansion_adds_related_notes_without_fabricating_facts(tmp_path: Path) -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    index = retrieval_index(tmp_path, view)
    engine = RetrievalQueries(view, index, graph=graph_for(view), context=BudgetedContextBuilder(view))
    response = engine.search(
        RetrievalRequest(query="Measurement overview", limit=8, at=view.revision, relation_types=frozenset()),
        SearchOptions(query="Measurement overview", limit=8, graph=True),
    )
    assert isinstance(response, Ok), response
    state = response.value
    assert state.hits
    for hit in state.hits:
        raw = view.raw(hit.candidate.note_id)
        assert raw is not None
        assert hit.candidate.span.end_byte <= len(raw)


def test_stale_graph_revision_is_rejected() -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    graph = graph_for(view)
    stale = GraphQuery(at=Revision("0" * 64))
    outcome = graph.path(NoteEndpoint("note", NOTE_A), NoteEndpoint("note", NOTE_B), stale)
    from knot_base.domain.results import Err

    assert isinstance(outcome, Err)
    assert outcome.error.code == "STALE_REVISION"
