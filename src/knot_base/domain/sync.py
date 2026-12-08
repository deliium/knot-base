"""Read-only local Git convergence observations and their projection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SyncRelation = Literal["equal", "ahead", "behind", "diverged", "unknown"]


@dataclass(frozen=True, slots=True)
class SyncObservation:
    relation: SyncRelation
    ahead: int
    behind: int
    head: str | None
    tracking_ref: str | None
    dirty: bool
    branch: str | None
    reason: str | None = None
    complete: bool = False


@dataclass(frozen=True, slots=True)
class SyncVerification:
    relation: SyncRelation
    ahead: int
    behind: int
    clean: bool
    index_state: str
    pending_proposals: int
    recovery_required: bool
    complete: bool
    caveat: str = "aligned means aligned to the last locally observed ref; fetching is operator work"

    @property
    def ok(self) -> bool:
        return self.relation == "equal" and self.clean and not self.recovery_required and self.complete

    def payload(self) -> dict[str, object]:
        return {
            "schema_version": 1,
            "relation": self.relation,
            "ahead": self.ahead,
            "behind": self.behind,
            "clean": self.clean,
            "index_state": self.index_state,
            "pending_proposals": self.pending_proposals,
            "recovery_required": self.recovery_required,
            "complete": self.complete,
            "ok": self.ok,
            "caveat": self.caveat,
        }


__all__ = ["SyncObservation", "SyncRelation", "SyncVerification"]
