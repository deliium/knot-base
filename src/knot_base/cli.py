"""Command-line edge for Knot Base.

Only this module prints user-facing command output. Application and domain code return
typed results; the CLI projects them to text/JSON and exit codes.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import sys
from collections.abc import Sequence

PROGRAM = "kb"
DISTRIBUTION = "knot-base"
INSTALL_ERROR = "ERROR [INSTALL_INVALID] distribution metadata is unavailable"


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
    return parser


def _print_version() -> int:
    version = distribution_version()
    if version is None:
        print(INSTALL_ERROR, file=sys.stderr)
        return 1
    print(version)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "version":
        return _print_version()
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
