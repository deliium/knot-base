from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
from pathlib import Path
from unittest import mock

from knot_base import cli

GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
}


def invoke(args: list[str], env: dict[str, str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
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


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    environment = {**os.environ, **GIT_ENV}
    for args in (
        ["-c", "init.defaultBranch=main", "init", "-q"],
        ["config", "user.name", "Fixture"],
        ["config", "user.email", "fixture@example.invalid"],
    ):
        subprocess.run(
            ["git", *args],
            cwd=path,
            check=True,
            capture_output=True,
            env=environment,
        )
    (path / "note.md").write_text("---\nid: 11111111-1111-4111-8111-111111111111\n---\n# Note\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True, capture_output=True, env=environment)
    subprocess.run(
        ["git", "commit", "-q", "-m", "seed"],
        cwd=path,
        check=True,
        capture_output=True,
        env=environment,
    )
    return path


def test_stable_command_surface_is_discoverable(deterministic_env: dict[str, str]) -> None:
    code, stdout, _stderr = invoke(["--help"], deterministic_env)
    assert code == 0
    for name in ("init", "vault", "source", "index", "search", "compile", "proposals", "review", "lint", "eval"):
        assert name in stdout
    code, stdout, _stderr = invoke(["vault", "--help"], deterministic_env)
    assert code == 0 and "scan" in stdout and "migrate-ids" in stdout
    code, stdout, _stderr = invoke(["source", "--help"], deterministic_env)
    assert code == 0 and "ingest" in stdout and "import" in stdout
    code, stdout, _stderr = invoke(["compile", "--help"], deterministic_env)
    assert code == 0 and "preview" in stdout and "stage" in stdout and "show" in stdout
    code, stdout, _stderr = invoke(["review", "--help"], deterministic_env)
    assert code == 0 and "--section" in stdout and "--operation" in stdout


def test_init_selects_existing_git_root_without_vault_edits(tmp_path: Path, deterministic_env: dict[str, str]) -> None:
    repo = make_repo(tmp_path / "vault")
    before = {path.relative_to(repo): path.read_bytes() for path in repo.rglob("*") if path.is_file()}
    code, stdout, stderr = invoke(["init", "--vault", str(repo), "--dry-run", "--json"], deterministic_env)
    assert code == 0, stderr
    payload = json.loads(stdout)["result"]
    assert payload["status"] == "would_select"
    config = Path(deterministic_env["XDG_CONFIG_HOME"]) / "knot-base" / "config.toml"
    assert not config.exists()

    code, stdout, stderr = invoke(["init", "--vault", str(repo), "--json"], deterministic_env)
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["status"] == "selected"
    assert config.exists()
    assert "root = " in config.read_text(encoding="utf-8")

    code, stdout, stderr = invoke(["init", "--vault", str(repo), "--json"], deterministic_env)
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["status"] == "unchanged"

    other = make_repo(tmp_path / "other")
    code, stdout, _stderr = invoke(["init", "--vault", str(other), "--json"], deterministic_env)
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "INVALID_CONFIG"

    after = {path.relative_to(repo): path.read_bytes() for path in repo.rglob("*") if path.is_file()}
    assert before == after


def test_init_rejects_non_git_and_xdg_overlap(tmp_path: Path, deterministic_env: dict[str, str]) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    code, stdout, _stderr = invoke(["init", "--vault", str(plain), "--json"], deterministic_env)
    assert code == 3
    assert json.loads(stdout)["error"]["code"] == "UNAVAILABLE"

    overlapping = make_repo(Path(deterministic_env["XDG_DATA_HOME"]) / "knot-base" / "vault")
    code, stdout, _stderr = invoke(["init", "--vault", str(overlapping), "--json"], deterministic_env)
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "UNSAFE_PATH"


def test_aliases_route_to_existing_read_only_handlers(fixture_vault: Path, deterministic_env: dict[str, str]) -> None:
    code, stdout, stderr = invoke(["vault", "scan", "--vault", str(fixture_vault), "--json"], deterministic_env)
    assert code == 0, stderr
    assert json.loads(stdout)["command"] == "vault_inspect"

    code, stdout, stderr = invoke(["lint", "--vault", str(fixture_vault), "--json"], deterministic_env)
    assert code == 0, stderr
    assert json.loads(stdout)["ok"] is True

    code, stdout, _stderr = invoke(
        ["source", "ingest", "--file", str(fixture_vault / "missing.md"), "--json"],
        deterministic_env,
    )
    assert code != 0
    assert "unknown command" not in stdout

    code, _stdout, _stderr = invoke(["review"], deterministic_env)
    assert code == 2


def test_compile_offline_and_cost_policy_reject_before_work(tmp_path: Path, deterministic_env: dict[str, str]) -> None:
    repo = make_repo(tmp_path / "vault")
    note = "11111111-1111-4111-8111-111111111111"
    code, stdout, _stderr = invoke(
        [
            "compile",
            "stage",
            "--note",
            note,
            "--vault",
            str(repo),
            "--max-cost",
            "1",
            "--json",
        ],
        deterministic_env,
    )
    assert code == 3
    assert json.loads(stdout)["error"]["code"] == "UNAVAILABLE"

    code, stdout, _stderr = invoke(
        [
            "compile",
            "stage",
            "--note",
            note,
            "--vault",
            str(repo),
            "--max-cost",
            "0",
            "--offline",
            "--no-llm",
            "--json",
        ],
        deterministic_env,
    )
    assert code != 0
    assert json.loads(stdout)["error"]["code"] in {"NOT_FOUND", "UNAVAILABLE", "INVALID_ARGUMENT"}


def test_proposal_list_cursor_is_versioned_and_restarts_on_stale_worklist(
    deterministic_env: dict[str, str],
) -> None:
    empty_vault = Path(deterministic_env["HOME"]) / "vault"
    empty_vault.mkdir(parents=True)
    code, stdout, stderr = invoke(["proposals", "list", "--vault", str(empty_vault), "--json"], deterministic_env)
    assert code == 0, stderr
    result = json.loads(stdout)["result"]
    assert result["proposals"] == []
    assert isinstance(result["worklist_digest"], str) and len(result["worklist_digest"]) == 64
    assert result["next_cursor"] is None and result["restart"] is False

    valid = cli._encode_proposal_cursor(0, result["worklist_digest"])
    code, stdout, stderr = invoke(
        ["proposals", "list", "--cursor", valid, "--vault", str(empty_vault), "--json"],
        deterministic_env,
    )
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["restart"] is False

    code, stdout, _stderr = invoke(
        ["proposals", "list", "--cursor", "not-a-cursor", "--vault", str(empty_vault), "--json"],
        deterministic_env,
    )
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "INVALID_ARGUMENT"

    stale = cli._encode_proposal_cursor(0, "0" * 64)
    code, stdout, stderr = invoke(
        ["proposals", "list", "--cursor", stale, "--vault", str(empty_vault), "--json"],
        deterministic_env,
    )
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["restart"] is True


def test_show_diff_reject_unsupported_cursor_and_wrong_verb_fields(
    tmp_path: Path, deterministic_env: dict[str, str]
) -> None:
    repo = make_repo(tmp_path / "vault")
    code, stdout, _stderr = invoke(
        [
            "proposals",
            "show",
            "--proposal",
            "p",
            "--version",
            "1",
            "--cursor",
            "x",
            "--vault",
            str(repo),
            "--json",
        ],
        deterministic_env,
    )
    assert code == 2
    assert json.loads(stdout)["error"]["code"] == "INVALID_ARGUMENT"

    code, _stdout, _stderr = invoke(
        [
            "proposals",
            "approve",
            "--proposal",
            "p",
            "--version",
            "1",
            "--digest",
            "0" * 64,
            "--reason",
            "unexpected",
        ],
        deterministic_env,
    )
    assert code == 2
