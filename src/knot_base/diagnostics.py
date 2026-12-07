"""Safe, structured diagnostics with injected time and identifiers."""

from __future__ import annotations

import json
import logging
import sys
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import IO, Any, Protocol, runtime_checkable

SAFE_EVENTS = frozenset(
    {
        "command_started",
        "check_completed",
        "command_finished",
        "command_failed",
        "state_transition",
        "port_call",
        "log_failure",
        "knowledge_snapshot_validated",
        "knowledge_snapshot_partial",
        "knowledge_records_decoded",
        "knowledge_record_refused",
        "knowledge_graph_built",
        "knowledge_graph_query",
        "knowledge_query_incomplete",
        "knowledge_command_completed",
        "retrieval_snapshot_ready",
        "retrieval_index_published",
        "retrieval_index_unavailable",
        "retrieval_completed",
        "retrieval_level_selected",
        "retrieval_graph_query",
        "context_selected",
        "semantic_fallback",
    }
)
SAFE_OPERATIONS = frozenset(
    {
        "version",
        "doctor",
        "apply",
        "review",
        "compile",
        "parse",
        "search",
        "index",
        "vault_inspect",
        "vault_parse",
        "vault_structure",
        "vault_ids",
        "source_import",
        "knowledge",
        "graph",
        "none",
    }
)
SAFE_ERROR_CODES = frozenset(
    {
        "INVALID_ARGUMENT",
        "INVALID_CONFIG",
        "UNSAFE_PATH",
        "UNAVAILABLE",
        "POLICY_DENIED",
        "APPROVAL_REQUIRED",
        "APPROVAL_INVALID",
        "NOT_FOUND",
        "STALE_REVISION",
        "IDENTITY_CONFLICT",
        "DESTINATION_CONFLICT",
        "RECOVERY_REQUIRED",
        "BUSY",
        "IO_FAILURE",
        "INTERNAL",
        "INSTALL_INVALID",
    }
)
SEVERITIES = frozenset({"debug", "info", "warning", "error"})


@runtime_checkable
class Clock(Protocol):
    def now(self) -> datetime: ...


@runtime_checkable
class IdFactory(Protocol):
    def new(self) -> uuid.UUID: ...


@dataclass(frozen=True, slots=True)
class SystemClock:
    def now(self) -> datetime:
        return datetime.now(tz=UTC)


@dataclass(frozen=True, slots=True)
class SystemIdFactory:
    def new(self) -> uuid.UUID:
        return uuid.uuid4()


def _validate_uuid(value: object) -> uuid.UUID:
    if not isinstance(value, uuid.UUID):
        raise ValueError("request id must be a UUID")
    if value.version != 4 or value.variant != uuid.RFC_4122:
        raise ValueError("request id must be UUIDv4")
    return value


def _validate_selector(value: str | None, allowed: frozenset[str], label: str) -> str | None:
    if value is None:
        return None
    if value not in allowed:
        raise ValueError(f"unknown {label}")
    return value


def _validate_count(value: int | None) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > 1_000_000:
        raise ValueError("count is out of range")
    return value


def _validate_elapsed(value: int | None) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > 86_400_000:
        raise ValueError("elapsed is out of range")
    return value


@dataclass(frozen=True, slots=True)
class DiagnosticRecord:
    event: str
    severity: str
    request_id: str
    timestamp: str
    operation: str | None = None
    error_code: str | None = None
    count: int | None = None
    elapsed_ms: int | None = None

    def to_public(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "event": self.event,
            "severity": self.severity,
            "request_id": self.request_id,
            "timestamp": self.timestamp,
        }
        if self.operation is not None:
            payload["operation"] = self.operation
        if self.error_code is not None:
            payload["error_code"] = self.error_code
        if self.count is not None:
            payload["count"] = self.count
        if self.elapsed_ms is not None:
            payload["elapsed_ms"] = self.elapsed_ms
        return payload


class DiagnosticSink:
    """A per-invocation sink. It accepts only allowlisted enum-like fields."""

    def __init__(self, stream: IO[str], clock: Clock, request_id: uuid.UUID) -> None:
        self._stream = stream
        self._clock = clock
        self._request_id = _validate_uuid(request_id)

    @property
    def request_id(self) -> uuid.UUID:
        return self._request_id

    def emit(
        self,
        event: str,
        severity: str = "info",
        *,
        operation: str | None = None,
        error_code: str | None = None,
        count: int | None = None,
        elapsed_ms: int | None = None,
    ) -> None:
        try:
            record = DiagnosticRecord(
                event=_validate_selector(event, SAFE_EVENTS, "event") or "log_failure",
                severity=_validate_selector(severity, SEVERITIES, "severity") or "error",
                request_id=str(self._request_id),
                timestamp=self._clock.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                operation=_validate_selector(operation, SAFE_OPERATIONS, "operation"),
                error_code=_validate_selector(error_code, SAFE_ERROR_CODES, "error code"),
                count=_validate_count(count),
                elapsed_ms=_validate_elapsed(elapsed_ms),
            )
        except (ValueError, TypeError):
            # Never print the rejected value or an exception; emit a safe fallback.
            fallback = {
                "event": "log_failure",
                "severity": "error",
                "request_id": str(self._request_id),
                "timestamp": self._clock.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            }
            self._stream.write(json.dumps(fallback, sort_keys=True, separators=(",", ":")) + "\n")
            self._stream.flush()
            return
        self._stream.write(json.dumps(record.to_public(), sort_keys=True, separators=(",", ":")) + "\n")
        self._stream.flush()


class SafeFormatter(logging.Formatter):
    """Formatter that cannot emit a record's raw message or exception."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Mapping[str, Any] = {
            "event": record.name,
            "severity": record.levelname.lower(),
            "count": 1,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def configure_logging(stream: IO[str] | None = None, *, verbose: bool = False) -> logging.Logger:
    logger = logging.getLogger("knot_base")
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(SafeFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.propagate = False
    return logger
