from __future__ import annotations

import pytest

from knot_base.application.retrieval_metrics import (
    mrr_at_10,
    recall_at_k,
    reciprocal_rank,
    summarize,
    zero_relevance_false_evidence_rate,
)


def test_recall_and_mrr_use_verified_identities() -> None:
    ranked = ("a", "b", "c")
    relevant = frozenset({"a", "c"})
    assert recall_at_k(ranked, relevant, 1) == 0.5
    assert recall_at_k(ranked, relevant, 5) == 1.0
    assert reciprocal_rank(ranked, relevant) == 1.0
    assert mrr_at_10((ranked,), (relevant,)) == 1.0


def test_duplicate_hits_do_not_inflate_recall() -> None:
    ranked = ("a", "a", "a")
    assert recall_at_k(ranked, frozenset({"a", "b"}), 10) == 0.5


def test_empty_relevance_tracks_false_evidence() -> None:
    assert zero_relevance_false_evidence_rate((("a",), ()), (frozenset(), frozenset())) == 0.5
    assert summarize((("a",), ()), (frozenset(), frozenset())).false_evidence_rate == 0.5


def test_negative_and_zero_k_are_rejected() -> None:
    with pytest.raises(ValueError):
        recall_at_k(("a",), frozenset({"a"}), 0)
    with pytest.raises(ValueError):
        recall_at_k(("a",), frozenset(), 1)
