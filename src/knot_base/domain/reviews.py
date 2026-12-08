"""Review lifecycle values and human confirmation records. Pure domain types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from knot_base.domain.identity import ContentHash, ProposalId

ReviewState = Literal[
    "DRAFT",
    "VALIDATED",
    "PENDING",
    "APPROVED",
    "REJECTED",
    "STALE",
    "FAILED",
    "APPLYING",
    "APPLIED",
    "ROLLED_BACK",
]


@dataclass(frozen=True, slots=True)
class ReviewRecord:
    proposal_id: ProposalId
    revision_number: int
    review_digest: ContentHash
    state: ReviewState
    sequence: int
    acknowledgement_digest: ContentHash | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        if self.revision_number < 1 or self.sequence < 0:
            raise ValueError("review record bounds are invalid")
        if self.state not in {
            "DRAFT",
            "VALIDATED",
            "PENDING",
            "APPROVED",
            "REJECTED",
            "STALE",
            "FAILED",
            "APPLYING",
            "APPLIED",
            "ROLLED_BACK",
        }:
            raise ValueError("unknown review lifecycle state")


@dataclass(frozen=True, slots=True)
class ReviewIntent:
    record: ReviewRecord
    challenge: str
    acknowledgements: tuple[str, ...]
    reviewer: str


@dataclass(frozen=True, slots=True)
class ReviewConfirmation:
    approved: bool
    challenge: str
    acknowledgements: tuple[str, ...]
    reviewer: str


__all__ = ["ReviewConfirmation", "ReviewIntent", "ReviewRecord", "ReviewState"]
