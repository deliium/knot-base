from __future__ import annotations

import contextlib
import importlib.metadata
import io
import subprocess
import sys

from knot_base import cli


def test_version_matches_installed_metadata() -> None:
    assert cli.distribution_version() == importlib.metadata.version("knot-base")


def test_version_command_prints_one_line() -> None:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert cli.main(["version"]) == 0
    assert out.getvalue().strip() == importlib.metadata.version("knot-base")


def test_version_flag_without_metadata_reports_install_invalid(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(cli, "distribution_version", lambda: None)
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        assert cli.main(["--version"]) == 1
    assert out.getvalue() == ""
    assert "INSTALL_INVALID" in err.getvalue()


def test_help_lists_program_and_commands() -> None:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            cli.main(["--help"])
        except SystemExit as exc:
            assert exc.code == 0
        else:  # pragma: no cover - argparse always exits for --help
            raise AssertionError("expected SystemExit")
    text = out.getvalue()
    assert "kb" in text
    assert "version" in text


def test_no_command_prints_help() -> None:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert cli.main([]) == 0
    assert "usage:" in out.getvalue()


def test_invalid_command_exits_two_with_usage() -> None:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            cli.main(["does-not-exist"])
        except SystemExit as exc:
            assert exc.code == 2
        else:  # pragma: no cover - argparse always exits
            raise AssertionError("expected SystemExit")
    assert "usage:" in err.getvalue()


def test_runtime_import_does_not_load_tooling_or_providers() -> None:
    code = (
        "import sys, knot_base.cli\n"
        "forbidden = {'pytest', 'mypy', 'slipcover', 'hypothesis', 'sqlite3'}\n"
        "loaded = forbidden & set(sys.modules)\n"
        "raise SystemExit(1 if loaded else 0)\n"
    )
    completed = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True)
    assert completed.returncode == 0, completed.stderr.decode()
