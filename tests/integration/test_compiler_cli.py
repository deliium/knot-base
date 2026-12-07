from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
from pathlib import Path
from unittest import mock

from tests.compiler_support import ATLAS_ID, COMPILER_VAULT
from tests.retrieval_support import hashes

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
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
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


def _vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    shutil.copytree(COMPILER_VAULT, root)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"})
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"],
        cwd=root,
        check=True,
    )
    return root


def test_preview_stage_show_and_resume_are_offline_and_do_not_write_vault(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    vault = _vault(tmp_path)
    before = hashes(vault)
    git_status = subprocess.run(["git", "status", "--porcelain"], cwd=vault, text=True, capture_output=True, check=True)
    assert invoke(["index", "build", "--vault", str(vault), "--json"], home)[0] == 0
    code, stdout, stderr = invoke(
        ["compile", "preview", "--vault", str(vault), "--note", str(ATLAS_ID), "--json"],
        home,
    )
    assert code == 0, stderr
    preview = json.loads(stdout)["result"]
    assert preview["status"] == "preview"
    assert preview["complete"] is True
    assert preview["actions"].get("CREATE", 0) >= 1
    assert preview["inference"] is None

    code, stdout, stderr = invoke(
        ["compile", "stage", "--vault", str(vault), "--note", str(ATLAS_ID), "--json", "--synthetic"],
        home,
    )
    assert code == 0, stderr
    first = json.loads(stdout)["result"]
    assert first["status"] == "draft"
    assert first["coverage"]["status"] in {"verified_bytes", "needs_review"}
    assert first["proposal_id"] and first["version"] == 1
    proposal = first["proposal_id"]
    created = [item for item in first["operations"] if item["note_id"] and item["kind"] == "create"]
    assert created

    code, stdout, _stderr = invoke(
        ["compile", "stage", "--vault", str(vault), "--note", str(ATLAS_ID), "--json", "--synthetic"],
        home,
    )
    assert code == 0
    repeated = json.loads(stdout)["result"]
    assert repeated["version"] == first["version"]
    assert repeated["digest"] == first["digest"]

    code, stdout, _stderr = invoke(
        ["compile", "show", "--vault", str(vault), "--proposal", proposal, "--version", "1", "--report", "--json"],
        home,
    )
    assert code == 0
    report = json.loads(stdout)["result"]["report"]
    assert report["status"] in {"verified_bytes", "needs_review"}
    assert report["counters"]["unresolved"] == 0
    assert report["counters"]["protected_bytes"] > 0

    note_id = created[0]["note_id"]
    code, stdout, _stderr = invoke(
        [
            "compile",
            "show",
            "--vault",
            str(vault),
            "--proposal",
            proposal,
            "--version",
            "1",
            "--note",
            note_id,
            "--json",
        ],
        home,
    )
    assert code == 0
    note = json.loads(stdout)["result"]
    assert note["markdown"]
    assert "| Alpha  | 0 ops/s" in note["markdown"] or "| small   | 0.00" in note["markdown"]

    after = hashes(vault)
    assert after == before
    status = subprocess.run(["git", "status", "--porcelain"], cwd=vault, text=True, capture_output=True, check=True)
    assert status.stdout == git_status.stdout


def test_archive_mode_keeps_exact_original_and_never_writes(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    vault = _vault(tmp_path)
    original = (vault / "atlas.md").read_bytes()
    before = hashes(vault)
    assert invoke(["index", "build", "--vault", str(vault), "--json"], home)[0] == 0
    code, stdout, stderr = invoke(
        [
            "compile",
            "stage",
            "--vault",
            str(vault),
            "--note",
            str(ATLAS_ID),
            "--identity",
            "archive",
            "--json",
        ],
        home,
    )
    assert code == 0, stderr
    result = json.loads(stdout)["result"]
    kinds = {item["kind"] for item in result["operations"]}
    assert "archive" in kinds
    assert "create" in kinds
    code, stdout, _stderr = invoke(
        [
            "compile",
            "show",
            "--vault",
            str(vault),
            "--proposal",
            result["proposal_id"],
            "--version",
            str(result["version"]),
            "--note",
            str(ATLAS_ID),
            "--json",
        ],
        home,
    )
    assert code == 0
    frozen = json.loads(stdout)["result"]
    assert frozen["role"] == "archive"
    assert frozen["markdown"].encode("utf-8") == original
    assert hashes(vault) == before


def test_staged_source_import_stages_a_read_only_draft(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    vault = _vault(tmp_path)
    before = hashes(vault)
    source = tmp_path / "imported.md"
    source.write_text(
        "# Imported\n\nA staged paragraph with `code` and a safe asset.\n\n![[assets/diagram.png|Imported diagram]]\n",
        encoding="utf-8",
    )
    code, stdout, stderr = invoke(["source", "import", "--file", str(source), "--json"], home)
    assert code == 0, stderr
    source_id = json.loads(stdout)["source"]["source_id"]
    assert invoke(["index", "build", "--vault", str(vault), "--json"], home)[0] == 0
    code, stdout, stderr = invoke(
        ["compile", "stage", "--vault", str(vault), "--source", source_id, "--json"],
        home,
    )
    assert code == 0, stderr
    result = json.loads(stdout)["result"]
    assert result["status"] in {"draft", "blocked"}
    if result["status"] == "draft":
        note_id = next(item["note_id"] for item in result["operations"] if item["note_id"])
        code, stdout, _stderr = invoke(
            [
                "compile",
                "show",
                "--vault",
                str(vault),
                "--proposal",
                result["proposal_id"],
                "--version",
                str(result["version"]),
                "--note",
                note_id,
                "--json",
            ],
            home,
        )
        assert code == 0
        markdown = json.loads(stdout)["result"]["markdown"]
        assert "staged paragraph" in markdown
        assert "![[assets/diagram.png|Imported diagram]]" in markdown
    assert hashes(vault) == before


def test_preview_without_index_or_xdg_does_not_create_state(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    vault = _vault(tmp_path)
    code, _stdout, stderr = invoke(
        ["compile", "preview", "--vault", str(vault), "--note", str(ATLAS_ID), "--json"],
        home,
    )
    assert code == 3
    assert "NOT_FOUND" in stderr
    assert not (home / "data" / "knot-base" / "retrieval").exists()


def test_malformed_compile_combinations_are_rejected(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    vault = _vault(tmp_path)
    for args in (
        ["compile", "preview", "--vault", str(vault), "--json"],
        ["compile", "preview", "--vault", str(vault), "--note", str(ATLAS_ID), "--source", "src-x", "--json"],
        ["compile", "preview", "--vault", str(vault), "--source", "src-x", "--identity", "archive", "--json"],
        [
            "compile",
            "show",
            "--vault",
            str(vault),
            "--proposal",
            "p",
            "--version",
            "1",
            "--report",
            "--note",
            str(ATLAS_ID),
            "--json",
        ],
    ):
        code, stdout, _stderr = invoke(args, home)
        assert code == 2, args
        if stdout:
            assert json.loads(stdout)["error"]["code"] == "INVALID_ARGUMENT"
