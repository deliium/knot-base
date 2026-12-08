"""Evidence gates for optional evaluation candidates (pure, no execution)."""

from __future__ import annotations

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


__all__ = ["CandidateAssessment", "CandidateRecord", "CandidateStatus", "Decision", "assess_candidate"]
