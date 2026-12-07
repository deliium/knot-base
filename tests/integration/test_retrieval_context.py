from __future__ import annotations

import shutil
from pathlib import Path

from tests.retrieval_support import FIXTURES, graph_for, knowledge_view, retrieval_index, write_note

from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.retrieval_queries import RetrievalQueries
from knot_base.domain.context import ContextBudget, ContextRequest, Utf8ByteEstimateTokenCounter
from knot_base.domain.results import Ok
from knot_base.domain.retrieval import RetrievalRequest
from knot_base.domain.retrieval_index import SearchOptions

DEEP_ID = "90000000-0000-4000-8000-000000000001"
SENTENCE = "Уникальный глубокий факт про калибровку датчика."


def deep_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    shutil.copytree(FIXTURES / "knowledge-vault", vault)
    body = (
        "Intro paragraph.\n\n"
        "## Outer section\n\n"
        "Outer body.\n\n"
        "### Inner section\n\n"
        f"{SENTENCE}\n\n"
        "#### Deepest\n\n"
        "A closing line.\n"
    )
    write_note(vault, "Deep.md", DEEP_ID, body, title="Deep note")
    return vault


def test_deep_heading_returns_precise_slice_and_heading_lines(tmp_path: Path) -> None:
    vault = deep_vault(tmp_path)
    view = knowledge_view(vault)
    index = retrieval_index(tmp_path / "index", view)
    engine = RetrievalQueries(view, index, graph=graph_for(view), context=BudgetedContextBuilder(view))
    response = engine.search(
        RetrievalRequest(query="калибровку датчика", limit=5, at=view.revision),
        SearchOptions(query="калибровку датчика", limit=5, context_tokens=512),
    )
    assert isinstance(response, Ok), response
    state = response.value
    assert state.hits
    focal = next(hit for hit in state.hits if hit.candidate.note_id.value == DEEP_ID)
    raw = view.raw(focal.candidate.note_id)
    assert raw is not None
    text = raw[focal.candidate.span.start_byte : focal.candidate.span.end_byte].decode("utf-8")
    assert SENTENCE in text
    assert state.context is not None
    assert state.context.rendered.count(SENTENCE) == 1
    assert "Inner section" in state.context.rendered
    # The whole document must not be pulled in as ancestor context.
    assert "Outer body." not in state.context.rendered or text != raw.decode("utf-8")


def test_zero_budget_keeps_hits_but_abstains_from_context(tmp_path: Path) -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    index = retrieval_index(tmp_path, view)
    engine = RetrievalQueries(view, index, context=BudgetedContextBuilder(view))
    response = engine.search(
        RetrievalRequest(query="atlas", limit=5, at=view.revision),
        SearchOptions(query="atlas", limit=5, context_tokens=0),
    )
    assert isinstance(response, Ok)
    assert response.value.hits
    assert response.value.context is None
    assert "CONTEXT_DISABLED" in response.value.diagnostics


def test_tiny_budget_abstains_without_erasing_ranked_hits(tmp_path: Path) -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    index = retrieval_index(tmp_path, view)
    engine = RetrievalQueries(view, index, context=BudgetedContextBuilder(view))
    response = engine.search(
        RetrievalRequest(query="atlas", limit=5, at=view.revision),
        SearchOptions(query="atlas", limit=5, context_tokens=1, context_bytes=64, context_characters=64),
    )
    assert isinstance(response, Ok)
    assert response.value.hits
    assert response.value.context is not None
    assert response.value.context.bundle.abstained


def test_l2_and_l3_downgrade_without_model_calls(tmp_path: Path) -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    index = retrieval_index(tmp_path, view)
    engine = RetrievalQueries(view, index, context=BudgetedContextBuilder(view))
    for level in ("L2_REASONING", "L3_DEEP"):
        response = engine.search(
            RetrievalRequest(query="atlas", limit=3, at=view.revision, level=level),
            SearchOptions(query="atlas", limit=3, level=level),
        )
        assert isinstance(response, Ok)
        assert response.value.requested_level == level
        assert response.value.effective_level == "L1_STRUCTURAL"
        assert "LEVEL_UNAVAILABLE" in response.value.diagnostics


def test_l0_has_no_context_and_refuses_graph_expansion(tmp_path: Path) -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    index = retrieval_index(tmp_path, view)
    engine = RetrievalQueries(view, index, graph=graph_for(view), context=BudgetedContextBuilder(view))
    response = engine.search(
        RetrievalRequest(query="atlas", limit=3, at=view.revision, level="L0_DIRECT"),
        SearchOptions(query="atlas", limit=3, level="L0_DIRECT", graph=True),
    )
    assert isinstance(response, Ok)
    assert response.value.context is None
    assert "GRAPH_LEVEL_UNAVAILABLE" in response.value.diagnostics


def test_context_builder_rejects_a_foreign_revision() -> None:
    from knot_base.domain.identity import Revision
    from knot_base.domain.results import Err

    view = knowledge_view(FIXTURES / "knowledge-vault")
    builder = BudgetedContextBuilder(view)
    request = ContextRequest(
        query="atlas",
        at=Revision("0" * 64),
        level="L1_STRUCTURAL",
        candidates=(),
        budget=ContextBudget(
            max_tokens=16,
            max_bytes=1024,
            max_characters=1024,
            tokenizer=Utf8ByteEstimateTokenCounter(),
        ),
    )
    result = builder.build_checked(request, view)
    assert isinstance(result, Err)
    assert result.error.code == "STALE_REVISION"
