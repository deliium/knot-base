from __future__ import annotations

from pathlib import Path

from knot_base.application.eval_metrics import coverage, score_cost, score_retrieval, span_recall_precision
from knot_base.domain.evaluation import (
    AnswerAtom,
    EvidenceAlternative,
    EvidenceGroup,
    JudgmentV1,
    RelationPath,
    RetrievalTraceV1,
    SpanLocator,
)
from knot_base.domain.results import Ok
from knot_base.runtime.paths import XdgPaths

NOTE_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
NOTE_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
NOTE_C = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


def _judgment(query_id: str, notes: tuple[str, ...], *, expected: str = "answer") -> JudgmentV1:
    groups = tuple(
        EvidenceGroup(
            (
                EvidenceAlternative(
                    note_id=note_id,
                    source_namespace="note",
                    source_id=f"{note_id}.md",
                    content_hash="0" * 64,
                    start_byte=0,
                    end_byte=10,
                    grade=2,
                ),
            )
        )
        for note_id in notes
    )
    return JudgmentV1(
        query_id=query_id,
        expected=expected,  # type: ignore[arg-type]
        atoms=(AnswerAtom("value", "units", "v1"),) if expected == "answer" else (),
        evidence_groups=groups,
        relation_paths=(),
        reason="not answerable" if expected == "abstain" else "",
    )


def _trace(
    query_id: str,
    ranked: tuple[str, ...],
    *,
    served: tuple[SpanLocator, ...] = (),
    abstained: bool = False,
    ranked_spans: tuple[SpanLocator, ...] = (),
    answer_value: str | None = None,
    note_hashes: tuple[tuple[str, str], ...] = (),
) -> RetrievalTraceV1:
    spans = ranked_spans or tuple(SpanLocator(note_id, 0, 15) for note_id in ranked)
    return RetrievalTraceV1(
        query_id=query_id,
        ranked_notes=ranked,
        ranked_spans=spans,
        served_spans=served,
        abstained=abstained,
        generation="g",
        revision="r",
        answer_value=answer_value,
        note_hashes=note_hashes,
    )


def test_rank_metrics_are_hand_checkable() -> None:
    judgment = _judgment("q1", (NOTE_A,))
    trace = _trace("q1", (NOTE_A, NOTE_B), served=(SpanLocator(NOTE_A, 0, 15),))
    report = score_retrieval((judgment,), (trace,))
    assert isinstance(report, Ok)
    value = report.value
    assert value.recall_1.value == 1.0
    assert value.recall_5.value == 1.0
    assert value.precision_1.value == 1.0
    assert value.mrr_10.value == 1.0
    assert value.ndcg_5.value == 1.0
    assert value.span_coverage.value == 1.0


def test_unranked_relevant_note_lowers_recall_but_not_final_coverage() -> None:
    judgment = _judgment("q1", (NOTE_A, NOTE_B))
    trace = _trace("q1", (NOTE_C, NOTE_A), served=(SpanLocator(NOTE_A, 0, 15),))
    report = score_retrieval((judgment,), (trace,))
    assert isinstance(report, Ok)
    assert report.value.recall_1.value == 0.0
    assert report.value.recall_5.value == 0.5
    assert report.value.precision_1.value == 0.0
    assert report.value.span_coverage.value == 0.5


def test_duplicate_spans_do_not_earn_repeated_credit() -> None:
    judgment = _judgment("q1", (NOTE_A,))
    span = SpanLocator(NOTE_A, 0, 15)
    trace = _trace("q1", (NOTE_A,), ranked_spans=(span, span, span))
    report = score_retrieval((judgment,), (trace,))
    assert isinstance(report, Ok)
    assert report.value.precision_5.value == 1 / 5
    recall, precision = span_recall_precision((judgment,), (trace,), k=5)
    assert recall.value == 1.0
    assert precision.value == 1 / 5


def test_missing_evidence_wrong_answer_and_abstention_are_distinct() -> None:
    judgments = (
        _judgment("missing", (NOTE_A,)),
        _judgment("wrong", (NOTE_A,)),
        _judgment("abstain", (), expected="abstain"),
        _judgment("false", (), expected="abstain"),
    )
    traces = (
        _trace("missing", (), abstained=True),
        _trace("wrong", (NOTE_B,), served=(SpanLocator(NOTE_B, 0, 15),)),
        _trace("abstain", (), abstained=True),
        _trace("false", (NOTE_B,), served=(SpanLocator(NOTE_B, 0, 15),)),
    )
    report = score_retrieval(judgments, traces)
    assert isinstance(report, Ok)
    counts = report.value.outcome_counts
    assert counts["missing_evidence"] == 1
    assert counts["unsupported_answer"] == 1
    assert counts["correct_abstention"] == 1
    assert counts["false_evidence"] == 1


def test_missing_trace_is_reported_not_silently_dropped() -> None:
    judgment = _judgment("q1", (NOTE_A,))
    report = score_retrieval((judgment,), ())
    assert isinstance(report, Ok)
    assert report.value.missing == 1
    assert report.value.eligible == 1
    assert report.value.recall_1.status == "null_denominator"
    assert report.value.outcome_counts["missing_trace"] == 1


def test_coverage_is_monotonic_and_bounded() -> None:
    judgment = _judgment("q1", (NOTE_A,))
    assert coverage(judgment, ()) == 0.0
    assert coverage(judgment, (SpanLocator(NOTE_A, 0, 5),)) == 0.0
    assert coverage(judgment, (SpanLocator(NOTE_A, 0, 15),)) == 1.0


def test_redundancy_uses_unique_bytes() -> None:
    judgment = _judgment("q1", (NOTE_A,))
    trace = _trace(
        "q1",
        (NOTE_A,),
        served=(SpanLocator(NOTE_A, 0, 10), SpanLocator(NOTE_A, 5, 15)),
    )
    report = score_retrieval((judgment,), (trace,))
    assert isinstance(report, Ok)
    assert report.value.span_redundancy.value == 0.25


def test_empty_judgment_set_is_null_not_zero() -> None:
    report = score_retrieval((), ())
    assert isinstance(report, Ok)
    assert report.value.recall_1.value is None
    assert report.value.recall_1.status == "null_denominator"


def test_cost_report_uses_same_workload_and_nulls_zero_correct() -> None:

    judgment = _judgment("q1", (NOTE_A,))
    trace = RetrievalTraceV1(
        query_id="q1",
        ranked_notes=(NOTE_A,),
        ranked_spans=(SpanLocator(NOTE_A, 0, 15),),
        served_spans=(SpanLocator(NOTE_A, 0, 15),),
        abstained=False,
        generation="g",
        revision="r",
        context_tokens=100,
        elapsed_ms=40,
    )
    report = score_retrieval((judgment,), (trace,))
    assert isinstance(report, Ok)
    cost = score_cost(report.value, (trace,), elapsed_ms=40, query_latency_ms=(40,), index_bytes=1024)
    assert cost.correct_grounded == 1
    assert cost.cost_ms_per_correct.value == 40.0
    assert cost.tokens_per_correct.value == 100.0
    assert cost.p50_latency_ms == 40
    assert cost.p95_latency_ms == 40

    empty = score_cost(report.value, (trace,), elapsed_ms=40, query_latency_ms=(40,), index_bytes=1024)
    assert empty.correct_grounded == 1
    zero = score_cost(
        score_retrieval((_judgment("q1", (NOTE_A,)),), ()).value,
        (),
        elapsed_ms=40,
        query_latency_ms=(),
        index_bytes=0,
    )
    assert zero.correct_grounded == 0
    assert zero.cost_ms_per_correct.value is None
    assert zero.cost_ms_per_correct.status == "null_denominator"


def test_incorrect_answer_with_full_evidence_is_distinct() -> None:
    judgment = _judgment("q1", (NOTE_A,))
    span = SpanLocator(NOTE_A, 0, 15)
    trace = _trace("q1", (NOTE_A,), served=(span,), answer_value="wrong")
    report = score_retrieval((judgment,), (trace,))
    assert isinstance(report, Ok)
    assert report.value.outcome_counts["incorrect_with_evidence"] == 1
    assert report.value.answer_correctness.value == 0.0
    assert report.value.answer_correctness.denominator == 1


def test_correct_answer_and_citation_hash_are_scored() -> None:
    judgment = _judgment("q1", (NOTE_A,))
    span = SpanLocator(NOTE_A, 0, 15)
    trace = _trace(
        "q1",
        (NOTE_A,),
        served=(span,),
        answer_value="value",
        note_hashes=((NOTE_A, "0" * 64),),
    )
    report = score_retrieval((judgment,), (trace,))
    assert isinstance(report, Ok)
    assert report.value.outcome_counts["correct_grounded"] == 1
    assert report.value.answer_correctness.value == 1.0
    assert report.value.citation_correctness.value == 1.0

    stale = _trace(
        "q1",
        (NOTE_A,),
        served=(span,),
        answer_value="value",
        note_hashes=((NOTE_A, "1" * 64),),
    )
    stale_report = score_retrieval((judgment,), (stale,))
    assert isinstance(stale_report, Ok)
    assert stale_report.value.citation_correctness.value == 0.0


def test_multi_hop_path_precision_and_recall() -> None:
    judgment = JudgmentV1(
        query_id="q1",
        expected="answer",
        atoms=(AnswerAtom("value"),),
        evidence_groups=(
            EvidenceGroup(
                (
                    EvidenceAlternative(NOTE_A, "note", f"{NOTE_A}.md", "0" * 64, 0, 10, 2),
                    EvidenceAlternative(NOTE_B, "note", f"{NOTE_B}.md", "0" * 64, 0, 10, 2),
                )
            ),
        ),
        relation_paths=(RelationPath(("rel",), (NOTE_A, NOTE_B)),),
    )
    complete = _trace("q1", (NOTE_A, NOTE_B), served=(SpanLocator(NOTE_A, 0, 15), SpanLocator(NOTE_B, 0, 15)))
    report = score_retrieval((judgment,), (complete,))
    assert isinstance(report, Ok)
    assert report.value.path_recall.value == 1.0
    assert report.value.path_precision.value == 1.0

    partial = _trace("q1", (NOTE_A,), served=(SpanLocator(NOTE_A, 0, 15),))
    partial_report = score_retrieval((judgment,), (partial,))
    assert isinstance(partial_report, Ok)
    assert partial_report.value.path_recall.value == 0.0
    assert partial_report.value.path_precision.value == 0.0


def test_xdg_paths_helper_is_importable() -> None:
    assert XdgPaths(
        config=Path("/tmp/c"), cache=Path("/tmp/k"), data=Path("/tmp/d"), state=Path("/tmp/s"), runtime=None
    )
