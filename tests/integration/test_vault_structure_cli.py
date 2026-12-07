from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
from unittest import mock

from knot_base import cli


def invoke(args: list[str], home: Path, **env: str) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    values = {"HOME": str(home)}
    values.update({key: value.replace("$HOME", str(home)) for key, value in env.items()})
    with (
        mock.patch.dict(os.environ, values, clear=True),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        try:
            code = cli.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, stdout.getvalue(), stderr.getvalue()


def test_structure_first_run_reuses_then_rebuilds(tmp_path: Path, fixture_vault: Path) -> None:
    vault = fixture_vault
    cache = str(tmp_path / "cache")
    first_code, first_out, _ = invoke(
        ["vault", "structure", "--vault", str(vault), "--json"], tmp_path, XDG_CACHE_HOME=cache
    )
    assert first_code == 0
    first = json.loads(first_out)
    assert first["parsed"] == 2
    assert first["reused"] == 0

    second_code, second_out, _ = invoke(
        ["vault", "structure", "--vault", str(vault), "--json"], tmp_path, XDG_CACHE_HOME=cache
    )
    assert second_code == 0
    second = json.loads(second_out)
    assert second["parsed"] == 0
    assert second["reused"] == 2
    assert second["manifests"] == first["manifests"]

    rebuild_code, rebuild_out, _ = invoke(
        ["vault", "structure", "--vault", str(vault), "--json", "--rebuild"], tmp_path, XDG_CACHE_HOME=cache
    )
    assert rebuild_code == 0
    rebuild = json.loads(rebuild_out)
    assert rebuild["parsed"] == 2
    assert rebuild["manifests"] == first["manifests"]


def test_structure_prune(tmp_path: Path, fixture_vault: Path) -> None:
    vault = fixture_vault
    cache = str(tmp_path / "cache")
    code, stdout, _ = invoke(
        ["vault", "structure", "--vault", str(vault), "--json", "--prune"], tmp_path, XDG_CACHE_HOME=cache
    )
    assert code == 0
    assert json.loads(stdout)["prune"] is not None


def test_structure_missing_vault(tmp_path: Path) -> None:
    code, stdout, _ = invoke(["vault", "structure", "--vault", str(tmp_path / "missing"), "--json"], tmp_path)
    assert code == 3
    assert json.loads(stdout)["error"]["code"] == "NOT_FOUND"
