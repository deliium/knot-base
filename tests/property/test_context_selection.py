from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from tests.retrieval_support import FIXTURES, knowledge_view

from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.retrieval_snapshot import RetrievalSnapshot
from knot_base.domain.context import (
    ContextBudget,
    ContextRequest,
    Utf8ByteEstimateTokenCounter,
    spans_overlap,
)
from knot_base.domain.results import Ok
from knot_base.domain.retrieval import RetrievalCandidate


@pytest.fixture(scope="module")
def view() -> RetrievalSnapshot:
    return knowledge_view(FIXTURES / "knowledge-vault")


def candidates(view: RetrievalSnapshot) -> tuple[RetrievalCandidate, ...]:
    seen: set[tuple[str, int, int]] = set()
    selected: list[RetrievalCandidate] = []
    for unit in view.units:
        key = (unit.note_id.value, unit.span.start_byte, unit.span.end_byte)
        if key in seen:
            continue
        seen.add(key)
        selected.append(
            RetrievalCandidate(
                note_id=unit.note_id,
                note_content_hash=unit.note_hash,
                node_id=unit.node_id,
                span=unit.span,
                result_type=unit.result_type,
                score=1.0 / (len(selected) + 1),
                rank=len(selected) + 1,
                path="lexical",
                origin="canonical_note",
            )
        )
        if len(selected) == 8:
            break
    return tuple(selected)


@settings(max_examples=25, deadline=None)
@given(tokens=st.integers(min_value=1, max_value=400))
def test_context_budget_and_non_overlap_hold(view: RetrievalSnapshot, tokens: int) -> None:
    builder = BudgetedContextBuilder(view)
    request = ContextRequest(
        query="atlas",
        at=view.revision,
        level="L1_STRUCTURAL",
        candidates=candidates(view),
        budget=ContextBudget(
            max_tokens=tokens,
            max_bytes=4096,
            max_characters=4096,
            tokenizer=Utf8ByteEstimateTokenCounter(),
        ),
    )
    outcome = builder.build_checked(request, view)
    assert isinstance(outcome, Ok)
    selection = outcome.value
    assert selection.bundle.used_tokens <= tokens
    assert selection.bundle.used_bytes <= 4096
    assert selection.bundle.used_characters <= 4096
    accepted: list[tuple[str, object]] = []
    for segment in selection.bundle.segments:
        assert segment.text
        for note_id, span in accepted:
            assert not (note_id == segment.note_id.value and spans_overlap(span, segment.span))  # type: ignore[arg-type]
        accepted.append((segment.note_id.value, segment.span))
