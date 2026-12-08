"""Pure evidence and ranking metrics for the offline evaluation study.

The scorer consumes only immutable judgments and completed traces. It never calls a
retriever, model, provider, index or writer.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from knot_base.domain.evaluation import (
    JudgmentV1,
    MetricResult,
    RetrievalScoreReport,
    RetrievalTraceV1,
    SpanLocator,
)
from knot_base.domain.results import Result, err, ok

DEFAULT_K_VALUES = (1, 5, 10)
_RRF_K = 60.0


def _ratio(numerator: float, denominator: float) -> MetricResult:
    if denominator <= 0:
        return MetricResult(None, numerator, denominator, "null_denominator")
    return MetricResult(numerator / denominator, numerator, denominator, "ok")


def _unique(values: list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            ordered.append(value)
    return tuple(ordered)


def _unique_spans(spans: tuple[SpanLocator, ...]) -> tuple[SpanLocator, ...]:
    seen: set[tuple[str, int, int]] = set()
    ordered: list[SpanLocator] = []
    for span in spans:
        key = (span.note_id, span.start_byte, span.end_byte)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(span)
    return tuple(ordered)


def note_grades(judgment: JudgmentV1) -> dict[str, int]:
    grades: dict[str, int] = {}
    for group in judgment.evidence_groups:
        for alternative in group.alternatives:
            grades[alternative.note_id] = max(grades.get(alternative.note_id, 0), alternative.grade)
    return grades


def _span_group(span: SpanLocator, judgment: JudgmentV1) -> int | None:
    for index, group in enumerate(judgment.evidence_groups):
        for alternative in group.alternatives:
            if (
                alternative.note_id == span.note_id
                and span.start_byte <= alternative.start_byte
                and span.end_byte >= alternative.end_byte
            ):
                return index
    return None


def _dcg(grades: list[int], k: int) -> float:
    total = 0.0
    for rank, grade in enumerate(grades[:k], start=1):
        total += (2**grade - 1) / math.log2(rank + 1)
    return total


def _ndcg(grades: dict[str, int], ranked: tuple[str, ...], k: int) -> float:
    if not grades:
        return 0.0
    actual = _dcg([grades.get(note_id, 0) for note_id in ranked], k)
    ideal = _dcg(sorted(grades.values(), reverse=True), k)
    if ideal <= 0:
        return 0.0
    return actual / ideal


def _merge_intervals(spans: list[SpanLocator]) -> int:
    by_note: dict[str, list[tuple[int, int]]] = {}
    for span in spans:
        by_note.setdefault(span.note_id, []).append((span.start_byte, span.end_byte))
    total = 0
    for intervals in by_note.values():
        intervals.sort()
        current_start, current_end = intervals[0]
        for start, end in intervals[1:]:
            if start <= current_end:
                current_end = max(current_end, end)
            else:
                total += current_end - current_start
                current_start, current_end = start, end
        total += current_end - current_start
    return total


def covered_groups(judgment: JudgmentV1, served: tuple[SpanLocator, ...]) -> set[int]:
    covered: set[int] = set()
    for index, group in enumerate(judgment.evidence_groups):
        if any(
            any(
                alternative.note_id == span.note_id
                and span.start_byte <= alternative.start_byte
                and span.end_byte >= alternative.end_byte
                for alternative in group.alternatives
            )
            for span in served
        ):
            covered.add(index)
    return covered


def coverage(judgment: JudgmentV1, served: tuple[SpanLocator, ...]) -> float:
    if not judgment.evidence_groups:
        return 1.0
    return len(covered_groups(judgment, served)) / len(judgment.evidence_groups)


def _citation_correct(
    judgment: JudgmentV1, served: tuple[SpanLocator, ...], covered: set[int], trace: RetrievalTraceV1
) -> float:
    if not covered:
        return 0.0
    hashes = dict(trace.note_hashes)
    correct = 0
    for index in covered:
        group = judgment.evidence_groups[index]
        for alternative in group.alternatives:
            if any(
                alternative.note_id == span.note_id
                and span.start_byte <= alternative.start_byte
                and span.end_byte >= alternative.end_byte
                for span in served
            ):
                observed = hashes.get(alternative.note_id)
                if observed is None or observed == alternative.content_hash:
                    correct += 1
                break
    return correct / len(covered)


def _path_scores(judgment: JudgmentV1, served: tuple[SpanLocator, ...]) -> tuple[float | None, float | None]:
    if not judgment.relation_paths:
        return None, None
    served_notes = {span.note_id for span in served}
    returned = 0
    supported = 0
    for path in judgment.relation_paths:
        endpoint_served = [endpoint in served_notes for endpoint in path.endpoints]
        if any(endpoint_served):
            returned += 1
            if all(endpoint_served):
                supported += 1
    recall = supported / len(judgment.relation_paths)
    precision = None if returned == 0 else supported / returned
    return recall, precision


def score_retrieval(
    judgments: tuple[JudgmentV1, ...],
    traces: tuple[RetrievalTraceV1, ...],
    *,
    k_values: tuple[int, ...] = DEFAULT_K_VALUES,
) -> Result[RetrievalScoreReport]:
    if not k_values or any(k <= 0 for k in k_values):
        return err("INVALID_ARGUMENT")
    if len({trace.query_id for trace in traces}) != len(traces):
        return err("INVALID_ARGUMENT")
    trace_by_query = {trace.query_id: trace for trace in traces}
    eligible = [judgment for judgment in judgments if judgment.expected == "answer"]
    missing = sum(1 for judgment in eligible if judgment.query_id not in trace_by_query)
    failed = sum(1 for trace in traces if "ERROR" in trace.diagnostics)

    recall_sums: dict[int, float] = {k: 0.0 for k in k_values}
    precision_sums: dict[int, float] = {k: 0.0 for k in k_values}
    span_recall_sums: dict[int, float] = {k: 0.0 for k in k_values}
    span_precision_sums: dict[int, float] = {k: 0.0 for k in k_values}
    ndcg_sums: dict[int, float] = {k: 0.0 for k in k_values}
    mrr_sum = 0.0
    coverage_sum = 0.0
    citation_sum = 0.0
    citation_cases = 0
    answer_sum = 0.0
    answer_cases = 0
    path_recall_sum = 0.0
    path_precision_sum = 0.0
    path_recall_cases = 0
    path_precision_cases = 0
    redundancy_sums: list[float] = []
    outcomes: Counter[str] = Counter()
    scored = 0

    for judgment in judgments:
        trace = trace_by_query.get(judgment.query_id)
        if judgment.expected == "abstain":
            if trace is None:
                outcomes["missing_trace"] += 1
            else:
                outcomes["correct_abstention" if trace.abstained else "false_evidence"] += 1
            continue
        if judgment.expected != "answer":
            outcomes["ambiguous"] += 1
            continue
        if trace is None:
            outcomes["missing_trace"] += 1
            continue
        scored += 1
        grades = note_grades(judgment)
        ranked_notes = _unique(list(trace.ranked_notes))
        ranked_spans = _unique_spans(trace.ranked_spans)
        served = _unique_spans(trace.served_spans)

        for k in k_values:
            covered_notes = len(set(grades) & set(ranked_notes[:k]))
            recall_sums[k] += covered_notes / len(grades)
            precision_sums[k] += covered_notes / k
            ndcg_sums[k] += _ndcg(grades, ranked_notes, k)
            span_groups: set[int] = set()
            credited_slots = 0
            for span in ranked_spans[:k]:
                group = _span_group(span, judgment)
                if group is not None and group not in span_groups:
                    span_groups.add(group)
                    credited_slots += 1
            span_recall_sums[k] += len(span_groups) / len(judgment.evidence_groups)
            span_precision_sums[k] += credited_slots / k
        for rank, note_id in enumerate(ranked_notes[:10], start=1):
            if note_id in grades:
                mrr_sum += 1.0 / rank
                break

        covered = coverage(judgment, served)
        coverage_sum += covered
        covered_indexes = covered_groups(judgment, served)
        if covered_indexes:
            citation_cases += 1
            citation_sum += _citation_correct(judgment, served, covered_indexes, trace)
        path_recall, path_precision = _path_scores(judgment, served)
        if path_recall is not None:
            path_recall_cases += 1
            path_recall_sum += path_recall
        if path_precision is not None:
            path_precision_cases += 1
            path_precision_sum += path_precision

        if trace.answer_value is not None:
            answer_cases += 1
            correct_answer = any(
                atom.value == trace.answer_value
                and (not trace.answer_unit or not atom.unit or atom.unit == trace.answer_unit)
                and (not trace.answer_version or not atom.version or atom.version == trace.answer_version)
                for atom in judgment.atoms
            )
            answer_sum += 1.0 if correct_answer else 0.0
            if correct_answer:
                outcomes["correct_grounded"] += 1
            elif covered >= 1.0:
                outcomes["incorrect_with_evidence"] += 1
            elif covered == 0.0:
                outcomes["unsupported_answer"] += 1
            else:
                outcomes["partial_evidence"] += 1
        elif trace.abstained or not served:
            outcomes["missing_evidence"] += 1
        elif covered >= 1.0:
            outcomes["correct_grounded_evidence"] += 1
        elif covered == 0.0:
            outcomes["unsupported_answer"] += 1
        else:
            outcomes["partial_evidence"] += 1

        total_bytes = sum(span.end_byte - span.start_byte for span in served)
        if total_bytes > 0:
            redundancy_sums.append(1.0 - _merge_intervals(list(served)) / total_bytes)

    def metric(values: dict[int, float], k: int) -> MetricResult:
        return _ratio(values.get(k, 0.0), scored)

    return ok(
        RetrievalScoreReport(
            cases=len(judgments),
            eligible=len(eligible),
            missing=missing,
            recall_1=metric(recall_sums, 1),
            recall_5=metric(recall_sums, 5),
            recall_10=metric(recall_sums, 10),
            precision_1=metric(precision_sums, 1),
            precision_5=metric(precision_sums, 5),
            precision_10=metric(precision_sums, 10),
            mrr_10=_ratio(mrr_sum, scored),
            ndcg_5=metric(ndcg_sums, 5),
            ndcg_10=metric(ndcg_sums, 10),
            span_coverage=_ratio(coverage_sum, scored),
            span_redundancy=_ratio(sum(redundancy_sums), len(redundancy_sums)),
            citation_correctness=_ratio(citation_sum, citation_cases),
            answer_correctness=_ratio(answer_sum, answer_cases),
            path_recall=_ratio(path_recall_sum, path_recall_cases),
            path_precision=_ratio(path_precision_sum, path_precision_cases),
            outcome_counts=dict(outcomes),
            failed_queries=failed,
        )
    )


def span_recall_precision(
    judgments: tuple[JudgmentV1, ...],
    traces: tuple[RetrievalTraceV1, ...],
    *,
    k: int = 5,
) -> tuple[MetricResult, MetricResult]:
    """Span-level discovery metrics kept separate from note-level ranking."""

    trace_by_query = {trace.query_id: trace for trace in traces}
    recall_sum = 0.0
    precision_sum = 0.0
    scored = 0
    for judgment in judgments:
        if judgment.expected != "answer" or judgment.query_id not in trace_by_query:
            continue
        scored += 1
        ranked_spans = _unique_spans(trace_by_query[judgment.query_id].ranked_spans)
        covered: set[int] = set()
        credited = 0
        for span in ranked_spans[:k]:
            group = _span_group(span, judgment)
            if group is not None and group not in covered:
                covered.add(group)
                credited += 1
        recall_sum += len(covered) / len(judgment.evidence_groups)
        precision_sum += credited / k
    return _ratio(recall_sum, scored), _ratio(precision_sum, scored)


@dataclass(frozen=True, slots=True)
class CostReport:
    elapsed_ms: int
    index_bytes: int
    context_tokens: int
    correct_grounded: int
    p50_latency_ms: int
    p95_latency_ms: int
    cost_ms_per_correct: MetricResult
    tokens_per_correct: MetricResult
    first_query_ms: int = 0
    index_elapsed_ms: int = 0
    peak_rss_bytes: int = 0
    repeat_mismatches: int = 0

    def __post_init__(self) -> None:
        if (
            min(
                self.elapsed_ms,
                self.index_bytes,
                self.context_tokens,
                self.correct_grounded,
                self.first_query_ms,
                self.index_elapsed_ms,
                self.peak_rss_bytes,
                self.repeat_mismatches,
            )
            < 0
        ):
            raise ValueError("cost counters must be nonnegative")
        if self.p50_latency_ms < 0 or self.p95_latency_ms < 0:
            raise ValueError("latency percentiles must be nonnegative")


def _nearest_rank(values: tuple[int, ...], percentile: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[min(index, len(ordered) - 1)]


def score_cost(
    report: RetrievalScoreReport,
    traces: tuple[RetrievalTraceV1, ...],
    *,
    elapsed_ms: int,
    query_latency_ms: tuple[int, ...],
    index_bytes: int,
    first_query_ms: int = 0,
    index_elapsed_ms: int = 0,
    peak_rss_bytes: int = 0,
    repeat_mismatches: int = 0,
    warm_latency_ms: tuple[int, ...] | None = None,
) -> CostReport:
    """Report operational cost with explicit units and zero-correct nulls."""

    if report.answer_correctness.denominator > 0:
        correct = report.outcome_counts.get("correct_grounded", 0)
    else:
        correct = report.outcome_counts.get("correct_grounded_evidence", 0)
    context_tokens = sum(trace.context_tokens for trace in traces)
    latencies = warm_latency_ms if warm_latency_ms is not None else query_latency_ms
    return CostReport(
        elapsed_ms=elapsed_ms,
        index_bytes=index_bytes,
        context_tokens=context_tokens,
        correct_grounded=correct,
        p50_latency_ms=_nearest_rank(latencies, 0.50),
        p95_latency_ms=_nearest_rank(latencies, 0.95),
        cost_ms_per_correct=_ratio(float(elapsed_ms), float(correct)),
        tokens_per_correct=_ratio(float(context_tokens), float(correct)),
        first_query_ms=first_query_ms,
        index_elapsed_ms=index_elapsed_ms,
        peak_rss_bytes=peak_rss_bytes,
        repeat_mismatches=repeat_mismatches,
    )


__all__ = [
    "DEFAULT_K_VALUES",
    "CostReport",
    "coverage",
    "covered_groups",
    "note_grades",
    "score_cost",
    "score_retrieval",
    "span_recall_precision",
]
