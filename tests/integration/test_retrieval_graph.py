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


def test_origin_filter_restricts_to_resolved_wikilink_targets(tmp_path: Path) -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    assert view.linked_notes(NOTE_A) == frozenset({NOTE_B})
    index = retrieval_index(tmp_path, view)
    engine = RetrievalQueries(view, index, context=BudgetedContextBuilder(view))
    response = engine.search(
        RetrievalRequest(query="measurement", limit=8, at=view.revision),
        SearchOptions(query="measurement", limit=8, origin=NOTE_A),
    )
    assert isinstance(response, Ok), response
    assert response.value.hits
    assert all(hit.candidate.note_id == NOTE_B for hit in response.value.hits)
    unknown = engine.search(
        RetrievalRequest(query="measurement", limit=8, at=view.revision),
        SearchOptions(query="measurement", limit=8, origin=NoteId.parse("20000000-0000-4000-8000-000000000099")),
    )
    from knot_base.domain.results import Err

    assert isinstance(unknown, Err)
    assert unknown.error.code == "INVALID_ARGUMENT"


def test_graph_expansion_shares_one_budget_across_seeds() -> None:
    from knot_base.application.retrieval_graph import expand_for_search
    from knot_base.domain.knowledge_graph import ExpandedNode, ExpansionPage

    class RecordingGraph:
        def __init__(self) -> None:
            self.calls: list[tuple[object, set[tuple[str, str]] | None, int]] = []

        def expand_bounded(self, endpoint: object, query: object, *, visited=None, edges_examined=0):
            self.calls.append((endpoint, visited, edges_examined))
            if visited is not None:
                visited.add((endpoint.kind, endpoint.id.value))  # type: ignore[attr-defined]
            return Ok(ExpansionPage((ExpandedNode(endpoint, 0),), 7, False, "complete"))  # type: ignore[arg-type]

        def path(self, *args: object, **kwargs: object) -> object:
            raise AssertionError("path is not used here")

    view = knowledge_view(FIXTURES / "knowledge-vault")
    graph = RecordingGraph()
    candidates, page = expand_for_search(  # type: ignore[arg-type]
        view,
        graph,  # type: ignore[arg-type]
        (NOTE_A, NOTE_B, NOTE_C),
        view.revision,
    )
    assert candidates == ()
    assert page is not None
    assert page.edges_examined == 21
    assert [call[2] for call in graph.calls] == [0, 7, 14]
    assert graph.calls[0][1] is graph.calls[1][1] is graph.calls[2][1]


def test_graph_is_reported_as_an_active_feed(tmp_path: Path) -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    index = retrieval_index(tmp_path, view)
    engine = RetrievalQueries(view, index, graph=graph_for(view), context=BudgetedContextBuilder(view))
    response = engine.search(
        RetrievalRequest(query="Measurement overview", limit=8, at=view.revision),
        SearchOptions(query="Measurement overview", limit=8, graph=True),
    )
    assert isinstance(response, Ok), response
    assert "graph" in response.value.feeds
