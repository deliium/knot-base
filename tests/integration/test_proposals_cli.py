from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
from unittest import mock

from knot_base import cli


def invoke(args: list[str], home: Path) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "XDG_DATA_HOME": str(home / "data"),
        "XDG_STATE_HOME": str(home / "state"),
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
    }
    with (
        mock.patch.dict(os.environ, env, clear=True),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        try:
            code = cli.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, stdout.getvalue(), stderr.getvalue()


def test_review_and_recovery_verbs_are_discoverable(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    code, stdout, _stderr = invoke(["proposals", "--help"], home)
    assert code == 0
    assert "approve" in stdout and "diff" in stdout
    code, stdout, _stderr = invoke(["recover", "--help"], home)
    assert code == 0
    assert "--rollback" in stdout
    code, _stdout, _stderr = invoke(["proposals", "stage"], home)
    assert code == 2


def test_read_only_list_and_disabled_mutations(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# A\n", encoding="utf-8")
    code, stdout, stderr = invoke(["proposals", "list", "--json", "--vault", str(vault)], home)
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["proposals"] == []
    code, stdout, _stderr = invoke(
        [
            "proposals",
            "apply",
            "--proposal",
            "p",
            "--version",
            "1",
            "--digest",
            "0" * 64,
            "--json",
        ],
        home,
    )
    assert code != 0
    assert json.loads(stdout)["error"]["code"] in {"UNAVAILABLE", "NOT_FOUND", "APPROVAL_REQUIRED", "INVALID_ARGUMENT"}
    code, stdout, _stderr = invoke(
        ["recover", "--transaction", "t", "--status", "--json"],
        home,
    )
    assert code != 0
    assert json.loads(stdout)["error"]["code"] in {"UNAVAILABLE", "NOT_FOUND", "RECOVERY_REQUIRED", "INVALID_ARGUMENT"}
