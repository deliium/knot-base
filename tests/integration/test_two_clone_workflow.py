from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
from pathlib import Path
from unittest import mock

from tests.conftest import copy_fixture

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


def _git(args: list[str], cwd: Path) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, **GIT_ENV},
    ).stdout.strip()


def _pair(tmp_path: Path) -> tuple[Path, Path, Path]:
    seed = copy_fixture(tmp_path / "seed")
    _git(["-c", "init.defaultBranch=main", "init", "-q"], seed)
    _git(["add", "-A"], seed)
    _git(["commit", "-qm", "seed"], seed)
    bare = tmp_path / "remote.git"
    _git(["init", "-q", "--bare", str(bare)], tmp_path)
    _git(["--git-dir", str(bare), "fetch", "--no-tags", str(seed), "refs/heads/main:refs/heads/main"], seed)
    for name in ("a", "b"):
        _git(["clone", "-q", "--no-local", "--branch", "main", str(bare), str(tmp_path / name)], tmp_path)
    return seed, bare, tmp_path / "a"


def _env(home: Path) -> dict[str, str]:
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "XDG_DATA_HOME": str(home / "data"),
        "XDG_STATE_HOME": str(home / "state"),
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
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


def _citations(env: dict[str, str], vault: Path, query: str) -> list[tuple[str, int, int, str]]:
    code, stdout, stderr = invoke(["search", query, "--level", "l1", "--vault", str(vault), "--json"], env)
    assert code == 0, stderr
    hits = json.loads(stdout)["result"]["hits"]
    return [
        (
            hit["citation"]["note_id"],
            hit["citation"]["start_byte"],
            hit["citation"]["end_byte"],
            hit["citation"]["note_hash"],
        )
        for hit in hits
    ]


def test_two_clones_converge_after_explicit_fetch_and_refresh(tmp_path: Path) -> None:
    _, bare, clone_a = _pair(tmp_path)
    clone_b = tmp_path / "b"
    home_a = tmp_path / "home-a"
    home_b = tmp_path / "home-b"
    home_c = tmp_path / "home-c"
    for home in (home_a, home_b, home_c):
        home.mkdir()
    env_a, env_b, env_c = _env(home_a), _env(home_b), _env(home_c)

    for env, clone in ((env_a, clone_a), (env_b, clone_b)):
        code, _stdout, stderr = invoke(["index", "build", "--vault", str(clone), "--json"], env)
        assert code == 0, stderr
    before_a = _citations(env_a, clone_a, "Measurement")
    before_b = _citations(env_b, clone_b, "Measurement")
    assert before_a == before_b

    atlas = clone_a / "Atlas.md"
    atlas.write_bytes(atlas.read_bytes() + b"\nConvergence marker.\n")
    _git(["add", "-A"], clone_a)
    _git(["commit", "-qm", "local edit"], clone_a)
    _git(["push", "-q", "origin", "main"], clone_a)

    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone_b), "--json"], env_b)
    assert code == 0
    assert json.loads(stdout)["result"]["relation"] == "equal"
    assert _citations(env_b, clone_b, "Measurement") == before_b

    _git(["fetch", "-q", "origin"], clone_b)
    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone_b), "--json"], env_b)
    assert code == 1
    assert json.loads(stdout)["result"]["relation"] == "behind"

    _git(["merge", "-q", "--ff-only", "origin/main"], clone_b)
    code, _stdout, stderr = invoke(["index", "refresh", "--vault", str(clone_b), "--json"], env_b)
    assert code == 0, stderr
    after_b = _citations(env_b, clone_b, "Convergence")
    assert after_b

    code, _stdout, stderr = invoke(["index", "build", "--vault", str(clone_b), "--json"], env_c)
    assert code == 0, stderr
    rebuilt = _citations(env_c, clone_b, "Convergence")
    assert rebuilt == after_b
    assert before_b != after_b or after_b

    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone_b), "--json"], env_b)
    assert code == 0
    assert json.loads(stdout)["result"]["relation"] == "equal"
    assert json.loads(stdout)["result"]["clean"] is True

    assert (bare / "refs" / "heads" / "main").exists()
