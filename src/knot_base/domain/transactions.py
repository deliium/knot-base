"""Durable transaction values for the sole trusted writer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from knot_base.domain.changes import CheckoutBinding
from knot_base.domain.identity import ContentHash, ProposalId, VaultRelativePath

TxnState = Literal[
    "PREPARING",
    "PREPARED",
    "APPLYING",
    "COMMITTED",
    "ROLLING_BACK",
    "ROLLED_BACK",
    "ABORTED_NO_EFFECT",
    "RECOVERY_REQUIRED",
]

TxnEventKind = Literal[
    "PREPARING",
    "PREPARED",
    "STEP_INTENT",
    "STEP_DONE",
    "ABORTED_NO_EFFECT",
    "COMMITTED",
    "ROLLBACK_INTENT",
    "ROLLBACK_DONE",
    "ROLLED_BACK",
    "RECOVERY_REQUIRED",
]

_TERMINAL = {"COMMITTED", "ROLLED_BACK", "ABORTED_NO_EFFECT"}


@dataclass(frozen=True, slots=True)
class TxnStep:
    ordinal: int
    op_id: str
    kind: str
    target: VaultRelativePath
    preimage_key: str | None
    postimage_key: str | None
    before_hash: ContentHash | None
    after_hash: ContentHash | None


@dataclass(frozen=True, slots=True)
class TxnManifest:
    version: int
    transaction_id: str
    proposal_id: ProposalId
    revision_number: int
    review_digest: ContentHash
    checkout: CheckoutBinding
    checkpoint_digest: ContentHash
    state_root_id: str
    steps: tuple[TxnStep, ...]

    def __post_init__(self) -> None:
        if self.version != 1:
            raise ValueError("unsupported transaction manifest version")
        if not self.transaction_id.strip() or not self.state_root_id.strip():
            raise ValueError("transaction identity is required")
        if self.revision_number < 1:
            raise ValueError("transaction revision must be positive")


@dataclass(frozen=True, slots=True)
class TxnEvent:
    sequence: int
    kind: TxnEventKind
    ordinal: int | None = None
    op_id: str | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        if self.sequence < 0:
            raise ValueError("transaction sequence must be nonnegative")


@dataclass(frozen=True, slots=True)
class TxnStateView:
    manifest: TxnManifest
    events: tuple[TxnEvent, ...]
    state: TxnState
    committed: bool
    durability_uncertain: bool = False

    def __post_init__(self) -> None:
        if self.committed and self.state != "COMMITTED":
            raise ValueError("only committed transactions report committed")


def state_from_events(events: tuple[TxnEvent, ...]) -> TxnState:
    state: TxnState = "PREPARING"
    for event in events:
        if event.kind == "PREPARING":
            state = "PREPARING"
        elif event.kind == "PREPARED":
            state = "PREPARED"
        elif event.kind == "STEP_INTENT":
            state = "APPLYING"
        elif event.kind in {"COMMITTED"}:
            state = "COMMITTED"
        elif event.kind == "ROLLBACK_INTENT":
            state = "ROLLING_BACK"
        elif event.kind == "ROLLED_BACK":
            state = "ROLLED_BACK"
        elif event.kind == "ABORTED_NO_EFFECT":
            state = "ABORTED_NO_EFFECT"
        elif event.kind == "RECOVERY_REQUIRED":
            state = "RECOVERY_REQUIRED"
    return state


def is_terminal(state: TxnState) -> bool:
    return state in _TERMINAL


@dataclass(frozen=True, slots=True)
class RecoveryStatus:
    transaction_id: str
    state: TxnState
    committed: bool
    durability_uncertain: bool
    detail: str = ""


__all__ = [
    "RecoveryStatus",
    "TxnEvent",
    "TxnEventKind",
    "TxnManifest",
    "TxnState",
    "TxnStateView",
    "TxnStep",
    "is_terminal",
    "state_from_events",
]
