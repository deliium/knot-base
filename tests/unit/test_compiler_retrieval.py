from __future__ import annotations

from pathlib import Path

from tests.compiler_support import snapshot_for, view_for
from tests.retrieval_support import retrieval_index

from knot_base.application.compiler_retrieval import gather_grounded_topics
from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.retrieval_queries import RetrievalQueries
from knot_base.domain.compilation import CompilationLimits
from knot_base.domain.results import Ok


def test_real_index_grounds_topics_with_exact_citations(tmp_path: Path) -> None:
    view = view_for()
    index = retrieval_index(tmp_path, view)
    queries = RetrievalQueries(view, index, context=BudgetedContextBuilder(view))
    snapshot = snapshot_for()
    grounded = gather_grounded_topics(snapshot, queries, CompilationLimits())
    assert isinstance(grounded, Ok), grounded
    topics = grounded.value
    assert topics
    grounded_topics = [topic for topic in topics if topic.citations]
    assert grounded_topics
    for topic in grounded_topics:
        for citation in topic.citations:
            assert citation.note_hash
            assert citation.span.end_byte > citation.span.start_byte
            assert citation.path.value


def test_topic_budget_marks_remaining_topics_partial() -> None:
    snapshot = snapshot_for()
    from tests.compiler_support import EmptySearch

    grounded = gather_grounded_topics(
        snapshot,
        EmptySearch(snapshot.revision, "g"),
        CompilationLimits(max_retrieval_calls=1, max_topic_groups=8),
    )
    assert isinstance(grounded, Ok)
    topics = grounded.value
    assert any(topic.status == "partial" for topic in topics)
    assert any("BUDGET_EXHAUSTED" in topic.diagnostics for topic in topics)


def test_stale_generation_is_distinguishable() -> None:
    snapshot = snapshot_for()
    from tests.compiler_support import EmptySearch

    class Stale(EmptySearch):
        def search(self, request, options):  # type: ignore[no-untyped-def]
            from knot_base.domain.results import Err, Error

            del request, options
            return Err(Error("STALE_REVISION"))

    grounded = gather_grounded_topics(snapshot, Stale(snapshot.revision, "g"), CompilationLimits())
    assert isinstance(grounded, Ok)
    assert all(topic.status == "stale" for topic in grounded.value)
