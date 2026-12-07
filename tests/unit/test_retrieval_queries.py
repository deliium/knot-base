from __future__ import annotations

from pathlib import Path

from tests.retrieval_support import FIXTURES, knowledge_view, retrieval_index

from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.retrieval_queries import RetrievalQueries
from knot_base.domain.results import Ok
from knot_base.domain.retrieval import RetrievalRequest
from knot_base.domain.retrieval_index import SearchOptions

VAULT = FIXTURES / "knowledge-vault"


def test_fusion_is_deterministic_deduplicated_and_ranked(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    engine = RetrievalQueries(view, index, context=BudgetedContextBuilder(view))
    request = RetrievalRequest(query="Measurement overview", limit=10, at=view.revision)
    options = SearchOptions(query="Measurement overview", limit=10)
    first = engine.search(request, options)
    second = engine.search(request, options)
    assert isinstance(first, Ok), first
    assert isinstance(second, Ok), second
    left = first.value
    right = second.value
    assert [hit.citation for hit in left.hits] == [hit.citation for hit in right.hits]
    identities = [
        (hit.candidate.note_id.value, hit.candidate.span.start_byte, hit.candidate.span.end_byte) for hit in left.hits
    ]
    assert len(identities) == len(set(identities))
    assert [hit.candidate.rank for hit in left.hits] == list(range(1, len(left.hits) + 1))
    assert all(hit.contributions for hit in left.hits)
    assert left.feeds


def test_exact_identity_tier_precedes_fuzzy_matches(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    engine = RetrievalQueries(view, index, context=BudgetedContextBuilder(view))
    note_id = "20000000-0000-4000-8000-000000000002"
    request = RetrievalRequest(query=note_id, limit=3, at=view.revision)
    outcome = engine.search(request, SearchOptions(query=note_id, limit=3))
    assert isinstance(outcome, Ok), outcome
    assert outcome.value.hits
    assert outcome.value.hits[0].candidate.note_id.value == note_id
    assert "identity" in {contribution.feed for contribution in outcome.value.hits[0].contributions}
