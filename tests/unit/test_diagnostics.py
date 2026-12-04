from __future__ import annotations

import io
import json
import logging
import uuid
from datetime import UTC, datetime

from knot_base.diagnostics import (
    DiagnosticSink,
    SafeFormatter,
    SystemClock,
    SystemIdFactory,
    configure_logging,
)

FIXED_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")


class FixedClock:
    def now(self) -> datetime:
        return datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)


class FixedIds:
    def new(self) -> uuid.UUID:
        return FIXED_ID


def test_fixed_time_and_uuid_produce_exact_json() -> None:
    stream = io.StringIO()
    sink = DiagnosticSink(stream, FixedClock(), FixedIds().new())
    sink.emit("command_started", "debug", operation="doctor")
    expected = (
        '{"event":"command_started","operation":"doctor","request_id":'
        '"11111111-1111-4111-8111-111111111111","severity":"debug",'
        '"timestamp":"2026-12-04T12:00:00.000000Z"}'
    )
    assert stream.getvalue().strip() == expected
    assert json.loads(stream.getvalue())["event"] == "command_started"


def test_invalid_request_ids_are_rejected() -> None:
    sink = DiagnosticSink(io.StringIO(), FixedClock(), FIXED_ID)
    assert sink.request_id == FIXED_ID
    try:
        DiagnosticSink(io.StringIO(), FixedClock(), uuid.UUID("11111111-1111-1111-1111-111111111111"))
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("non-v4 id must be rejected")


def test_unknown_fields_are_rejected_without_leaking() -> None:
    stream = io.StringIO()
    sink = DiagnosticSink(stream, FixedClock(), FIXED_ID)
    secret = "/home/alice/.ssh/id_ed25519\n\x1b[31mTOKEN=swordfish"
    sink.emit("command_started", "info", operation=secret)
    sink.emit(secret, "info")
    output = stream.getvalue()
    assert "swordfish" not in output
    assert "alice" not in output
    assert "\x1b" not in output
    for line in output.splitlines():
        payload = json.loads(line)
        assert payload["event"] == "log_failure"
        assert set(payload) == {"event", "severity", "request_id", "timestamp"}


def test_counts_and_elapsed_are_bounded() -> None:
    stream = io.StringIO()
    sink = DiagnosticSink(stream, FixedClock(), FIXED_ID)
    sink.emit("port_call", "debug", operation="parse", count=10, elapsed_ms=5)
    payload = json.loads(stream.getvalue())
    assert payload["count"] == 10
    assert payload["elapsed_ms"] == 5
    sink.emit("port_call", "debug", count=-1)
    assert json.loads(stream.getvalue().splitlines()[-1])["event"] == "log_failure"


def test_safe_formatter_never_emits_message_or_exception() -> None:
    formatter = SafeFormatter()
    record = logging.LogRecord(
        name="knot_base",
        level=logging.ERROR,
        pathname="/home/alice/secret.py",
        lineno=1,
        msg="password=swordfish",
        args=(),
        exc_info=None,
    )
    rendered = formatter.format(record)
    assert "swordfish" not in rendered
    assert "alice" not in rendered
    assert json.loads(rendered)["severity"] == "error"


def test_configure_logging_does_not_duplicate_handlers() -> None:
    stream = io.StringIO()
    first = configure_logging(stream, verbose=True)
    second = configure_logging(stream, verbose=False)
    assert first is second
    assert len(second.handlers) == 1


def test_system_clock_and_ids_are_valid() -> None:
    now = SystemClock().now()
    assert now.tzinfo is UTC
    generated = SystemIdFactory().new()
    assert generated.version == 4
