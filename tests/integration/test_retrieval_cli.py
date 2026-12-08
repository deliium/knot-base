from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
from unittest import mock

from tests.retrieval_support import FIXTURES, hashes

from knot_base import cli

VAULT = FIXTURES / "knowledge-vault"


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


def test_index_build_then_search_and_graph_are_offline(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    before = hashes(VAULT)
    code, stdout, stderr = invoke(["index", "build", "--vault", str(VAULT), "--json"], home)
    assert code == 0, stderr
    assert stderr == ""
    built = json.loads(stdout)
    assert built["result"]["backend"] == "sqlite-fts5"
    assert built["result"]["units"] > 0

    code, stdout, stderr = invoke(
        ["search", "Measurement overview", "--vault", str(VAULT), "--limit", "3", "--json"], home
    )
    assert code == 0, stderr
    payload = json.loads(stdout)
    assert payload["ok"] is True
    result = payload["result"]
    assert result["status"] == "ok"
    assert result["effective_level"] == "L1_STRUCTURAL"
    assert result["hits"]
    assert result["hits"][0]["citation"]["note_hash"]
    assert result["context"]["rendered"]
    assert result["coverage"]["documents"] >= 1
    assert result["coverage"]["trees"] >= 1
    assert result["coverage"]["tree_schema_version"] == 1
    assert result["coverage"]["graph_relations"] >= 1
    assert result["coverage"]["graph_schema_version"] == 2
    assert result["coverage"]["index_schema_version"] == 2
    assert result["source_block_coverage"]
    assert result["model"]["generative"] == "DISABLED"

    code, stdout, stderr = invoke(
        [
            "graph",
            "path",
            "--from",
            "20000000-0000-4000-8000-000000000001",
            "--to",
            "20000000-0000-4000-8000-000000000003",
            "--vault",
            str(VAULT),
            "--json",
        ],
        home,
    )
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["state"] == "found"
    assert hashes(VAULT) == before


def test_search_before_index_build_fails_without_writing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    code, _stdout, stderr = invoke(["search", "atlas", "--vault", str(VAULT), "--json"], home)
    assert code == 3
    assert "NOT_FOUND" in stderr
    assert not (home / "data" / "knot-base" / "retrieval").exists()


def test_no_evidence_uses_zero_exit_and_explicit_status(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    assert invoke(["index", "build", "--vault", str(VAULT), "--json"], home)[0] == 0
    code, stdout, _stderr = invoke(["search", "zzzz-nothing-here", "--vault", str(VAULT), "--json"], home)
    assert code == 0, _stderr
    result = json.loads(stdout)["result"]
    assert result["status"] == "abstained"
    assert "NO_EVIDENCE" in result["diagnostics"]


def test_dense_variant_without_opt_in_is_rejected(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    code, stdout, _stderr = invoke(
        ["search", "atlas", "--vault", str(VAULT), "--dense-variant", "raw-leaf-v1", "--json"], home
    )
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "INVALID_ARGUMENT"


def test_l0_graph_request_reports_level_diagnostic(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    assert invoke(["index", "build", "--vault", str(VAULT), "--json"], home)[0] == 0
    code, stdout, stderr = invoke(
        ["search", "atlas", "--vault", str(VAULT), "--level", "l0", "--graph", "--json"], home
    )
    assert code == 0, stderr
    result = json.loads(stdout)["result"]
    assert result["context"] is None
    assert "GRAPH_LEVEL_UNAVAILABLE" in result["diagnostics"]
