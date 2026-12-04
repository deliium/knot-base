"""Command-line edge for Knot Base.

Only this module prints user-facing command output. Application and domain code return
typed results; the CLI projects them to text/JSON and exit codes.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from knot_base.diagnostics import (
    DiagnosticSink,
    SystemClock,
    SystemIdFactory,
    configure_logging,
)
from knot_base.domain.results import Error, Ok
from knot_base.runtime.doctor import DoctorReport, inspect

PROGRAM = "kb"
DISTRIBUTION = "knot-base"
INSTALL_ERROR = "ERROR [INSTALL_INVALID] distribution metadata is unavailable"

EXIT_CODES: dict[str, int] = {
    "INVALID_ARGUMENT": 2,
    "INVALID_CONFIG": 2,
    "UNSAFE_PATH": 2,
    "UNAVAILABLE": 3,
    "POLICY_DENIED": 3,
    "APPROVAL_REQUIRED": 3,
    "APPROVAL_INVALID": 3,
    "NOT_FOUND": 3,
    "STALE_REVISION": 4,
    "IDENTITY_CONFLICT": 4,
    "DESTINATION_CONFLICT": 4,
    "RECOVERY_REQUIRED": 4,
    "BUSY": 4,
    "IO_FAILURE": 1,
    "INTERNAL": 1,
    "INSTALL_INVALID": 1,
}


def exit_code_for(code: str | None) -> int:
    if code is None:
        return 1
    return EXIT_CODES.get(code, 1)


def distribution_version() -> str | None:
    try:
        return importlib.metadata.version(DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROGRAM,
        description="Local-first, human-guided knowledge compiler for Obsidian-native Markdown.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {distribution_version() or 'unknown'}",
        help="show the installed version and exit",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    subparsers.add_parser("version", help="print the installed distribution version")
    doctor = subparsers.add_parser("doctor", help="run read-only local diagnostics")
    doctor.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    doctor.add_argument("--json", action="store_true", help="emit one structured JSON object")
    doctor.add_argument("--verbose", action="store_true", help="emit debug diagnostics to stderr")
    return parser


def _print_version() -> int:
    version = distribution_version()
    if version is None:
        print(INSTALL_ERROR, file=sys.stderr)
        return 1
    print(version)
    return 0


def _doctor_payload(report: DoctorReport, correlation_id: str) -> dict[str, object]:
    error: dict[str, object] | None
    if isinstance(report.outcome, Ok):
        error = None
    else:
        error = Error(
            report.outcome.error.code,
            retryable=report.outcome.error.retryable,
            correlation_id=correlation_id,
        ).to_public()
    return {
        "schema_version": 1,
        "ok": report.ok,
        "checks": [{"id": check.id, "status": check.status, "code": check.code} for check in report.checks],
        "error": error,
    }


def _print_doctor_text(report: DoctorReport) -> None:
    for check in report.checks:
        suffix = f" ({check.code})" if check.code else ""
        print(f"{check.id}: {check.status}{suffix}")
    if report.ok:
        print("OK")
    else:
        print(f"FAILED ({report.error_code})")


def _run_doctor(args: argparse.Namespace) -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if verbose:
        sink.emit("command_started", "debug", operation="doctor")

    report = inspect(os.environ, Path.home(), args.vault, sys.platform)

    if verbose:
        for check in report.checks:
            sink.emit(
                "check_completed",
                "debug",
                operation="doctor",
                error_code=check.code if check.status == "failed" else None,
                count=1,
            )
    if report.ok:
        if verbose:
            sink.emit("command_finished", "debug", operation="doctor")
    else:
        sink.emit("command_failed", "warning", operation="doctor", error_code=report.error_code)

    if args.json:
        import json

        print(json.dumps(_doctor_payload(report, str(request_id)), sort_keys=True, separators=(",", ":")))
    else:
        _print_doctor_text(report)
    return 0 if report.ok else exit_code_for(report.error_code)


def _dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "version":
        return _print_version()
    if args.command == "doctor":
        return _run_doctor(args)
    parser.error(f"unknown command: {args.command}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _dispatch(args, parser)
    except Exception:
        print("ERROR [INTERNAL] an internal error occurred", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
