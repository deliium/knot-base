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
    uuid_issue_count: int | None = None
    reference_issue_count: int | None = None
    caveat: str = "aligned means aligned to the last locally observed ref; fetching is operator work"

    @property
    def issues_ok(self) -> bool:
        # Broken wikilinks are advisory in Obsidian; UUID integrity is canonical.
        return self.uuid_issue_count == 0

    @property
    def ok(self) -> bool:
        return (
            self.relation == "equal" and self.clean and not self.recovery_required and self.complete and self.issues_ok
        )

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
            "uuid_issue_count": self.uuid_issue_count,
            "reference_issue_count": self.reference_issue_count,
            "complete": self.complete,
            "ok": self.ok,
            "caveat": self.caveat,
        }


__all__ = ["SyncObservation", "SyncRelation", "SyncVerification"]
