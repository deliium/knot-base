from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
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


def invoke(args: list[str], home: Path, extra_env: dict[str, str] | None = None) -> tuple[int, str, str]:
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
    if extra_env:
        env.update(extra_env)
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


def _pair(tmp_path: Path, *, seed_mutator: object | None = None) -> tuple[Path, Path, Path, Path]:
    seed = tmp_path / "seed"
    _seed(seed)
    if seed_mutator is not None:
        seed_mutator(seed)  # type: ignore[operator]
        _git(["add", "-A"], seed)
        _git(["commit", "-qm", "mutate"], seed)
    bare = tmp_path / "remote.git"
    _git(["init", "-q", "--bare", str(bare)], tmp_path)
    _git(["--git-dir", str(bare), "fetch", "--no-tags", str(seed), "refs/heads/main:refs/heads/main"], seed)
    _git(["remote", "add", "origin", str(bare)], seed)
    clone = tmp_path / "clone"
    _git(["clone", "-q", "--no-local", "--branch", "main", str(bare), str(clone)], tmp_path)
    return seed, bare, clone, tmp_path / "home"


def test_sync_verify_reports_divergence_and_refuses_fast_forward(tmp_path: Path) -> None:
    seed, bare, clone, home = _pair(tmp_path)
    home.mkdir()
    (seed / "note.md").write_text("---\nid: 11111111-1111-4111-8111-111111111111\n---\n# Remote\n", encoding="utf-8")
    _git(["add", "-A"], seed)
    _git(["commit", "-qm", "remote"], seed)
    _git(["push", "-q", "origin", "main"], seed)

    (clone / "local.md").write_text("---\nid: 22222222-2222-4222-8222-222222222222\n---\n# Local\n", encoding="utf-8")
    _git(["add", "-A"], clone)
    _git(["commit", "-qm", "local"], clone)
    _git(["fetch", "-q", "origin"], clone)

    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone), "--json"], home)
    assert code == 1
    result = json.loads(stdout)["result"]
    assert result["relation"] == "diverged"
    assert result["complete"] is True

    merge = subprocess.run(
        ["git", "merge", "--ff-only", "origin/main"],
        cwd=clone,
        capture_output=True,
        text=True,
        env={**os.environ, **GIT_ENV},
    )
    assert merge.returncode != 0
    assert (clone / "local.md").exists()
    assert bare.exists()


def test_sync_verify_reports_unknown_without_tracking_ref(tmp_path: Path) -> None:
    root = tmp_path / "plain"
    _seed(root)
    home = tmp_path / "home"
    home.mkdir()
    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(root), "--json"], home)
    assert code == 1
    result = json.loads(stdout)["result"]
    assert result["relation"] == "unknown"
    assert result["complete"] is False


def test_sync_verify_reports_uuid_and_reference_issue_counts(tmp_path: Path) -> None:
    def mutate(seed: Path) -> None:
        (seed / "duplicate.md").write_text(
            "---\nid: 11111111-1111-4111-8111-111111111111\n---\n# Duplicate\n\n[[Missing target]]\n",
            encoding="utf-8",
        )

    _seed_value, _bare, clone, home = _pair(tmp_path, seed_mutator=mutate)
    home.mkdir()
    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone), "--json"], home)
    assert code == 1
    result = json.loads(stdout)["result"]
    assert result["uuid_issue_count"] is not None and result["uuid_issue_count"] >= 1
    assert result["reference_issue_count"] is not None and result["reference_issue_count"] >= 1


def test_sync_verify_never_invokes_mutating_git_subcommands(tmp_path: Path) -> None:
    _seed_value, _bare, clone, home = _pair(tmp_path)
    home.mkdir()
    real_git = shutil.which("git")
    assert real_git
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "git.log"
    shim = bindir / "git"
    shim.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$1" >> "$KB_GIT_LOG"\n'
        'case "$1" in\n'
        "  add|commit|push|pull|merge|rebase|reset|checkout|branch|worktree|switch|fetch|gc) exit 97 ;;\n"
        "esac\n"
        f'exec "{real_git}" "$@"\n',
        encoding="utf-8",
    )
    shim.chmod(0o755)
    code, stdout, stderr = invoke(
        ["sync", "verify", "--vault", str(clone), "--json"],
        home,
        extra_env={"PATH": f"{bindir}:{os.environ.get('PATH', '')}", "KB_GIT_LOG": str(log)},
    )
    assert code == 0, (stdout, stderr)
    invoked = log.read_text(encoding="utf-8").splitlines()
    assert invoked
    forbidden = {
        "add",
        "commit",
        "push",
        "pull",
        "merge",
        "rebase",
        "reset",
        "checkout",
        "branch",
        "worktree",
        "switch",
        "fetch",
        "gc",
    }
    assert not forbidden & set(invoked)
