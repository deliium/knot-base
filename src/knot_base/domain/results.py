"""Domain values shared by every edge. Standard library only."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, Literal, TypeAlias, TypeVar

T = TypeVar("T")

Severity: TypeAlias = Literal["info", "warning", "error", "blocking"]

ERROR_TEXT: dict[str, str] = {
    "INVALID_ARGUMENT": "The request contains an invalid argument.",
    "INVALID_CONFIG": "The local configuration is malformed or unsupported.",
    "UNSAFE_PATH": "The requested path is unsafe.",
    "UNAVAILABLE": "A required capability is unavailable.",
    "POLICY_DENIED": "Local policy denied the request.",
    "APPROVAL_REQUIRED": "Human approval is required.",
    "APPROVAL_INVALID": "The approval is missing, stale or does not match this change.",
    "NOT_FOUND": "The requested item was not found.",
    "STALE_REVISION": "The vault or proposal revision changed; create a fresh proposal.",
    "IDENTITY_CONFLICT": "The note identity is missing, invalid or ambiguous.",
    "DESTINATION_CONFLICT": "A destination collides with existing content.",
    "RECOVERY_REQUIRED": "A previous operation needs reconciliation before continuing.",
    "BUSY": "Another operation holds the vault lock.",
    "IO_FAILURE": "A local I/O operation failed.",
    "INTERNAL": "An internal error occurred.",
    "INSTALL_INVALID": "The installed distribution is incomplete.",
}

# Error codes whose only safe retry is to re-run after the transient condition clears.
RETRYABLE_CODES = frozenset({"BUSY"})


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    severity: Severity
    subject_ref: str | None = None

    def is_blocking(self) -> bool:
        return self.severity == "blocking"


@dataclass(frozen=True, slots=True)
class Error:
    code: str
    retryable: bool = False
    correlation_id: str = ""

    def message(self) -> str:
        return ERROR_TEXT.get(self.code, ERROR_TEXT["INTERNAL"])

    def to_public(self) -> dict[str, object]:
        return {
            "code": self.code,
            "retryable": self.retryable,
            "correlation_id": self.correlation_id,
            "message": self.message(),
        }


@dataclass(frozen=True, slots=True)
class Ok(Generic[T]):
    value: T
    issues: tuple[Issue, ...] = ()


@dataclass(frozen=True, slots=True)
class Err:
    error: Error
    issues: tuple[Issue, ...] = ()


Result: TypeAlias = Ok[T] | Err


def ok(value: T, issues: tuple[Issue, ...] = ()) -> Result[T]:
    return Ok(value, issues)


def err(code: str, *, retryable: bool = False, correlation_id: str = "") -> Result[T]:
    return Err(Error(code, retryable=retryable or code in RETRYABLE_CODES, correlation_id=correlation_id))


def is_ok(value: Result[T]) -> bool:
    return isinstance(value, Ok)


def has_blocking(issues: tuple[Issue, ...]) -> bool:
    return any(issue.is_blocking() for issue in issues)
