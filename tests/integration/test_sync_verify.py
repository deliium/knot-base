from __future__ import annotations

import contextlib
import hashlib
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


def _git(args: list[str], cwd: Path) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, **GIT_ENV},
    )
    return completed.stdout.strip()


def _seed(root: Path) -> None:
    root.mkdir(parents=True)
    _git(["-c", "init.defaultBranch=main", "init", "-q"], root)
    (root / "note.md").write_text("---\nid: 11111111-1111-4111-8111-111111111111\n---\n# Note\n", encoding="utf-8")
    _git(["add", "-A"], root)
    _git(["commit", "-qm", "seed"], root)


def _clone(tmp_path: Path) -> Path:
    seed = tmp_path / "seed"
    _seed(seed)
    bare = tmp_path / "remote.git"
    _git(["init", "-q", "--bare", str(bare)], tmp_path)
    _git(["--git-dir", str(bare), "fetch", "--no-tags", str(seed), "refs/heads/main:refs/heads/main"], seed)
    clone = tmp_path / "clone"
    _git(["clone", "-q", "--no-local", "--branch", "main", str(bare), str(clone)], tmp_path)
    return clone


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


def test_sync_verify_equal_ahead_behind_dirty_without_mutation(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    clone = _clone(tmp_path)
    index = clone / ".git" / "index"
    before = hashlib.sha256(index.read_bytes()).hexdigest()

    code, stdout, stderr = invoke(["sync", "verify", "--vault", str(clone), "--json"], home)
    assert code == 0, stderr
    result = json.loads(stdout)["result"]
    assert result["relation"] == "equal" and result["clean"] is True
    assert hashlib.sha256(index.read_bytes()).hexdigest() == before

    (clone / "note.md").write_text("---\nid: 11111111-1111-4111-8111-111111111111\n---\n# Changed\n", encoding="utf-8")
    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone), "--json"], home)
    assert code == 1
    assert json.loads(stdout)["result"]["clean"] is False

    _git(["checkout", "--", "note.md"], clone)
    _git(["commit", "-q", "--allow-empty", "-m", "ahead"], clone)
    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone), "--json"], home)
    assert code == 1
    assert json.loads(stdout)["result"]["relation"] == "ahead"

    _git(["reset", "-q", "--hard", "origin/main"], clone)
    seed = tmp_path / "seed"
    (seed / "note.md").write_text("---\nid: 11111111-1111-4111-8111-111111111111\n---\n# Remote\n", encoding="utf-8")
    _git(["add", "-A"], seed)
    _git(["commit", "-qm", "remote"], seed)
    bare = tmp_path / "remote.git"
    _git(["--git-dir", str(bare), "fetch", "--no-tags", str(seed), "refs/heads/main:refs/heads/main"], seed)
    _git(["fetch", "-q", "origin"], clone)
    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone), "--json"], home)
    assert code == 1
    assert json.loads(stdout)["result"]["relation"] == "behind"
