from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from knot_base.application.eval_metrics import coverage, score_retrieval
from knot_base.domain.evaluation import (
    AnswerAtom,
    EvidenceAlternative,
    EvidenceGroup,
    JudgmentV1,
    RetrievalTraceV1,
    SpanLocator,
)
from knot_base.domain.results import Ok

NOTES = st.sampled_from(
    [
        "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
    ]
)


def _judgment(note_id: str) -> JudgmentV1:
    return JudgmentV1(
        query_id="q1",
        expected="answer",
        atoms=(AnswerAtom("v"),),
        evidence_groups=(EvidenceGroup((EvidenceAlternative(note_id, "note", f"{note_id}.md", "0" * 64, 0, 10, 2),)),),
        relation_paths=(),
    )


@settings(max_examples=40, deadline=None)
@given(NOTES, st.integers(min_value=1, max_value=20), st.integers(min_value=1, max_value=20))
def test_coverage_is_bounded(note_id: str, start: int, length: int) -> None:
    judgment = _judgment(note_id)
    span = SpanLocator(note_id, start, start + length)
    value = coverage(judgment, (span,))
    assert value in {0.0, 1.0}
    assert 0.0 <= value <= 1.0


@settings(max_examples=40, deadline=None)
@given(NOTES)
def test_adding_a_supporting_span_never_lowers_coverage(note_id: str) -> None:
    judgment = _judgment(note_id)
    before = coverage(judgment, ())
    after = coverage(judgment, (SpanLocator(note_id, 0, 15),))
    assert after >= before


@settings(max_examples=40, deadline=None)
@given(NOTES, st.lists(NOTES, max_size=5))
def test_scores_are_bounded_and_deterministic(note_id: str, ranked: list[str]) -> None:
    judgment = _judgment(note_id)
    trace = RetrievalTraceV1(
        query_id="q1",
        ranked_notes=tuple(ranked),
        ranked_spans=tuple(SpanLocator(item, 0, 15) for item in ranked),
        served_spans=(SpanLocator(note_id, 0, 15),),
        abstained=False,
        generation="g",
        revision="r",
    )
    first = score_retrieval((judgment,), (trace,))
    second = score_retrieval((judgment,), (trace,))
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert first.value == second.value
    for metric in (
        first.value.recall_1,
        first.value.recall_5,
        first.value.precision_1,
        first.value.mrr_10,
        first.value.ndcg_10,
        first.value.span_coverage,
        first.value.span_redundancy,
    ):
        if metric.value is not None:
            assert 0.0 <= metric.value <= 1.0


@settings(max_examples=30, deadline=None)
@given(NOTES)
def test_duplicate_ranked_spans_do_not_increase_credit(note_id: str) -> None:
    judgment = _judgment(note_id)
    span = SpanLocator(note_id, 0, 15)
    unique = RetrievalTraceV1(
        query_id="q1",
        ranked_notes=(note_id,),
        ranked_spans=(span,),
        served_spans=(span,),
        abstained=False,
        generation="g",
        revision="r",
    )
    duplicated = RetrievalTraceV1(
        query_id="q1",
        ranked_notes=(note_id, note_id),
        ranked_spans=(span, span, span),
        served_spans=(span, span),
        abstained=False,
        generation="g",
        revision="r",
    )
    first = score_retrieval((judgment,), (unique,))
    second = score_retrieval((judgment,), (duplicated,))
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert first.value.precision_5 == second.value.precision_5
    assert first.value.recall_5 == second.value.recall_5
