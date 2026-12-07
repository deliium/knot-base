"""Small, deterministic retrieval metrics for offline benchmark fixtures."""

from __future__ import annotations

from dataclasses import dataclass


def recall_at_k(ranked: tuple[str, ...], relevant: frozenset[str], k: int) -> float:
    if not relevant:
        raise ValueError("recall requires at least one relevant identity")
    if k <= 0:
        raise ValueError("k must be positive")
    return len(set(ranked[:k]) & relevant) / len(relevant)


def reciprocal_rank(ranked: tuple[str, ...], relevant: frozenset[str], k: int = 10) -> float:
    if k <= 0:
        raise ValueError("k must be positive")
    for index, identity in enumerate(ranked[:k], start=1):
        if identity in relevant:
            return 1.0 / index
    return 0.0


def mrr_at_10(rankings: tuple[tuple[str, ...], ...], judgments: tuple[frozenset[str], ...]) -> float:
    if len(rankings) != len(judgments):
        raise ValueError("rankings and judgments must align")
    if not rankings:
        return 0.0
    return sum(reciprocal_rank(ranked, relevant) for ranked, relevant in zip(rankings, judgments, strict=True)) / len(
        rankings
    )


def zero_relevance_false_evidence_rate(
    rankings: tuple[tuple[str, ...], ...],
    judgments: tuple[frozenset[str], ...],
) -> float:
    """Fraction of no-relevance cases that returned any hit."""

    if len(rankings) != len(judgments):
        raise ValueError("rankings and judgments must align")
    empty = [(ranked, relevant) for ranked, relevant in zip(rankings, judgments, strict=True) if not relevant]
    if not empty:
        return 0.0
    return sum(1 for ranked, _relevant in empty if ranked) / len(empty)


@dataclass(frozen=True, slots=True)
class MetricReport:
    cases: int
    recall_1: float
    recall_5: float
    recall_10: float
    mrr_10: float
    false_evidence_rate: float
    measured: bool = True


def summarize(rankings: tuple[tuple[str, ...], ...], judgments: tuple[frozenset[str], ...]) -> MetricReport:
    if len(rankings) != len(judgments):
        raise ValueError("rankings and judgments must align")
    scored = [(ranked, relevant) for ranked, relevant in zip(rankings, judgments, strict=True) if relevant]
    if not scored:
        return MetricReport(0, 0.0, 0.0, 0.0, 0.0, zero_relevance_false_evidence_rate(rankings, judgments))
    recall_1 = sum(recall_at_k(ranked, relevant, 1) for ranked, relevant in scored) / len(scored)
    recall_5 = sum(recall_at_k(ranked, relevant, 5) for ranked, relevant in scored) / len(scored)
    recall_10 = sum(recall_at_k(ranked, relevant, 10) for ranked, relevant in scored) / len(scored)
    mrr = mrr_at_10(tuple(ranked for ranked, _ in scored), tuple(relevant for _, relevant in scored))
    return MetricReport(
        cases=len(rankings),
        recall_1=recall_1,
        recall_5=recall_5,
        recall_10=recall_10,
        mrr_10=mrr,
        false_evidence_rate=zero_relevance_false_evidence_rate(rankings, judgments),
    )


__all__ = [
    "MetricReport",
    "mrr_at_10",
    "recall_at_k",
    "reciprocal_rank",
    "summarize",
    "zero_relevance_false_evidence_rate",
]
