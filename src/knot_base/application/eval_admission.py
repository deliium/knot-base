"""Evidence gates for optional evaluation candidates (pure, no execution)."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Literal

CandidateStatus = Literal["EVALUATED", "DEFERRED", "LICENSE-BLOCKED", "NOT TESTED"]
Decision = Literal["PASS", "NO-GO", "INSUFFICIENT EVIDENCE"]


@dataclass(frozen=True, slots=True)
class CandidateRecord:
    candidate_id: str
    source_url: str
    release: str
    spdx: str
    license_verified: bool
    closure_verified: bool
    maintenance_verified: bool
    offline_ready: bool
    measured: bool
    notes: str = ""

    def __post_init__(self) -> None:
        for value in (self.candidate_id, self.source_url, self.release, self.spdx):
            if not isinstance(value, str) or not value:
                raise ValueError("candidate fields must be nonempty text")


@dataclass(frozen=True, slots=True)
class CandidateAssessment:
    candidate_id: str
    status: CandidateStatus
    decision: Decision
    reasons: tuple[str, ...]


def assess_candidate(record: CandidateRecord) -> CandidateAssessment:
    reasons: list[str] = []
    if not record.license_verified:
        reasons.append("licence evidence is missing or failed")
        return CandidateAssessment(record.candidate_id, "LICENSE-BLOCKED", "NO-GO", tuple(reasons))
    if not record.closure_verified:
        reasons.append("transitive/native closure is not verified")
    if not record.maintenance_verified:
        reasons.append("maintenance/version support is not verified")
    if not record.offline_ready:
        reasons.append("offline/no-download operation is not qualified")
    if reasons:
        return CandidateAssessment(record.candidate_id, "DEFERRED", "INSUFFICIENT EVIDENCE", tuple(reasons))
    if not record.measured:
        return CandidateAssessment(
            record.candidate_id,
            "NOT TESTED",
            "INSUFFICIENT EVIDENCE",
            ("licence and isolation are recorded but no governed comparison ran",),
        )
    return CandidateAssessment(record.candidate_id, "EVALUATED", "PASS", ())


@dataclass(frozen=True, slots=True)
class QualityEvidence:
    metric: str
    base: tuple[float, ...]
    candidate: tuple[float, ...]
    families: tuple[str, ...] = ()
    min_point_gain_pp: float = 5.0
    min_samples: int = 30
    min_families: int = 10


@dataclass(frozen=True, slots=True)
class QualityAssessment:
    metric: str
    sample_size: int
    family_count: int
    base_mean: float
    candidate_mean: float
    delta_pp: float
    lower_pp: float
    upper_pp: float
    decision: Decision
    reasons: tuple[str, ...]


def paired_bootstrap_delta(
    base: tuple[float, ...],
    candidate: tuple[float, ...],
    *,
    seed: int = 0,
    draws: int = 10_000,
) -> tuple[float, float, float]:
    """Return the paired mean delta and a seeded 95% percentile interval."""

    if not base or len(base) != len(candidate):
        raise ValueError("paired samples must be nonempty and equal length")
    if draws <= 0:
        raise ValueError("bootstrap draws must be positive")
    differences = [right - left for left, right in zip(base, candidate, strict=True)]
    rng = random.Random(seed)
    size = len(differences)
    means: list[float] = []
    for _ in range(draws):
        means.append(sum(differences[rng.randrange(size)] for _ in range(size)) / size)
    means.sort()
    lower = means[max(0, int(0.025 * draws))]
    upper = means[min(len(means) - 1, int(0.975 * draws))]
    return sum(differences) / size, lower, upper


def assess_quality(evidence: QualityEvidence) -> QualityAssessment:
    if len(evidence.base) != len(evidence.candidate) or not evidence.base:
        raise ValueError("paired samples must be nonempty and equal length")
    sample_size = len(evidence.base)
    family_count = len(set(evidence.families)) if evidence.families else sample_size
    base_mean = sum(evidence.base) / sample_size
    candidate_mean = sum(evidence.candidate) / sample_size
    delta, lower, upper = paired_bootstrap_delta(evidence.base, evidence.candidate)
    delta_pp = delta * 100.0
    lower_pp = lower * 100.0
    upper_pp = upper * 100.0
    reasons: list[str] = []
    if sample_size < evidence.min_samples:
        reasons.append(f"only {sample_size} paired samples; {evidence.min_samples} required")
    if family_count < evidence.min_families:
        reasons.append(f"only {family_count} topic families; {evidence.min_families} required")
    if reasons:
        decision: Decision = "INSUFFICIENT EVIDENCE"
    elif delta_pp >= evidence.min_point_gain_pp and lower_pp > 0:
        decision = "PASS"
        reasons.append(f"paired gain {delta_pp:.2f} pp with lower bound {lower_pp:.2f} pp")
    elif delta_pp < 0 or upper_pp <= 0:
        decision = "NO-GO"
        reasons.append(f"paired gain {delta_pp:.2f} pp with upper bound {upper_pp:.2f} pp")
    else:
        decision = "INSUFFICIENT EVIDENCE"
        reasons.append(f"paired gain {delta_pp:.2f} pp with interval [{lower_pp:.2f}, {upper_pp:.2f}] pp")
    return QualityAssessment(
        metric=evidence.metric,
        sample_size=sample_size,
        family_count=family_count,
        base_mean=base_mean,
        candidate_mean=candidate_mean,
        delta_pp=delta_pp,
        lower_pp=lower_pp,
        upper_pp=upper_pp,
        decision=decision,
        reasons=tuple(reasons),
    )


__all__ = [
    "CandidateAssessment",
    "CandidateRecord",
    "CandidateStatus",
    "Decision",
    "QualityAssessment",
    "QualityEvidence",
    "assess_candidate",
    "assess_quality",
    "paired_bootstrap_delta",
]
