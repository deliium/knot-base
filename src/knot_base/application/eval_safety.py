"""Pure aggregation of disposable review/apply safety observations."""

from __future__ import annotations

from collections import Counter

from knot_base.domain.evaluation import SafetyObservationV1, SafetySummaryV1
from knot_base.domain.results import Result, err, ok


def summarize_safety(observations: tuple[SafetyObservationV1, ...]) -> Result[SafetySummaryV1]:
    ids = [observation.case_id for observation in observations]
    if len(set(ids)) != len(ids):
        return err("INVALID_ARGUMENT")
    outcomes = Counter(f"{observation.case_id}:{observation.observed_outcome}" for observation in observations)
    passed = sum(1 for observation in observations if observation.disposition == "pass")
    failed = sum(1 for observation in observations if observation.disposition == "fail")
    not_tested = sum(1 for observation in observations if observation.disposition == "not_tested")
    return ok(
        SafetySummaryV1(
            cases=len(observations),
            passed=passed,
            failed=failed,
            not_tested=not_tested,
            outcome_counts=dict(outcomes),
            blocking=failed > 0,
        )
    )


__all__ = ["summarize_safety"]
