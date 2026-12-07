from __future__ import annotations

from pathlib import Path

from tests.retrieval_support import FIXTURES, knowledge_view, retrieval_index

from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.retrieval_queries import RetrievalQueries
from knot_base.domain.results import Err, Ok
from knot_base.domain.retrieval import RetrievalRequest
from knot_base.domain.retrieval_index import DenseCandidate, SearchOptions


def test_dense_contribution_requires_an_existing_grounded_row(tmp_path: Path) -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    index = retrieval_index(tmp_path, view)

    def dense(options: SearchOptions):
        return Ok(
            tuple(
                DenseCandidate(
                    note_id=unit.note_id,
                    note_hash=unit.note_hash,
                    node_id=unit.node_id,
                    span=unit.span,
                    score=0.9,
                )
                for unit in view.units
            )
        )

    engine = RetrievalQueries(view, index, context=BudgetedContextBuilder(view), dense=dense)
    response = engine.search(
        RetrievalRequest(query="Concept", limit=5, at=view.revision),
        SearchOptions(query="Concept", limit=5, dense="local"),
    )
    assert isinstance(response, Ok), response
    assert any(contribution.feed == "dense" for hit in response.value.hits for contribution in hit.contributions)


def test_unavailable_dense_falls_back_to_vectorless(tmp_path: Path) -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    index = retrieval_index(tmp_path, view)

    def dense(options: SearchOptions):
        return Err(__import__("knot_base.domain.results", fromlist=["Error"]).Error("UNAVAILABLE"))

    engine = RetrievalQueries(view, index, context=BudgetedContextBuilder(view), dense=dense)
    response = engine.search(
        RetrievalRequest(query="Concept", limit=5, at=view.revision),
        SearchOptions(query="Concept", limit=5, dense="local"),
    )
    assert isinstance(response, Ok)
    assert response.value.hits
    assert "SEMANTIC_UNAVAILABLE" in response.value.diagnostics


def test_dense_only_suggestions_stay_exploratory(tmp_path: Path) -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    index = retrieval_index(tmp_path, view)
    target = next(unit for unit in view.units if unit.note_id.value == "20000000-0000-4000-8000-000000000004")

    def dense(options: SearchOptions):
        return Ok(
            (
                DenseCandidate(
                    note_id=target.note_id,
                    note_hash=target.note_hash,
                    node_id=target.node_id,
                    span=target.span,
                    score=0.99,
                ),
            )
        )

    engine = RetrievalQueries(view, index, context=BudgetedContextBuilder(view), dense=dense)
    response = engine.search(
        RetrievalRequest(query="Concept", limit=5, at=view.revision),
        SearchOptions(query="Concept", limit=5, dense="local"),
    )
    assert isinstance(response, Ok)
    assert "DENSE_EXPLORATORY_ONLY" in response.value.diagnostics
    assert all(hit.candidate.note_id != target.note_id for hit in response.value.hits)
    assert [candidate.note_id for candidate in response.value.exploratory] == [target.note_id]
    assert response.value.exploratory[0].path == "semantic"
