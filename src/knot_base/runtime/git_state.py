"""Bounded, read-only Git probes.

Only fixed read-only verbs are invoked. Optional locks are disabled so the index is not
refreshed, and the environment is sanitized of prompt/proxy behaviour.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from knot_base.domain.git import GitState
from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.results import Result, err, ok

_HEAD = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_PROXY_KEYS = {
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
}


def _environment() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in _PROXY_KEYS}
    env.update(
        {
            "GIT_OPTIONAL_LOCKS": "0",
            "LC_ALL": "C",
            "TZ": "UTC",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "/bin/false",
        }
    )
    return env


def _run(root: Path, argv: list[str], timeout: float) -> tuple[int, bytes, str | None]:
    try:
        completed = subprocess.run(
            argv,
            cwd=root,
            env=_environment(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return -1, b"", "git_missing"
    except subprocess.TimeoutExpired:
        return -1, b"", "timeout"
    return completed.returncode, completed.stdout, None


def _probe_paths(root: Path, timeout: float, max_paths: int) -> tuple[tuple[VaultRelativePath, ...], bool, bool]:
    code, output, problem = _run(
        root,
        [
            "git",
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--ignore-submodules=all",
        ],
        timeout,
    )
    if problem is not None or code != 0:
        return (), False, False
    records = output.split(b"\x00")
    changed: list[VaultRelativePath] = []
    truncated = False
    index = 0
    while index < len(records):
        record = records[index]
        index += 1
        if not record:
            continue
        if len(record) < 4:
            continue
        status = record[:2].decode("ascii", errors="replace")
        raw_path = record[3:]
        try:
            path = VaultRelativePath(os.fsdecode(raw_path))
        except ValueError:
            continue
        changed.append(path)
        if status[0] in {"R", "C"} and index < len(records):
            index += 1
        if len(changed) >= max_paths:
            truncated = True
            break
    changed.sort()
    return tuple(changed), True, truncated


def probe_git(root: Path, *, timeout_seconds: float = 10.0, max_paths: int = 1000) -> Result[GitState]:
    if not isinstance(root, Path) or not root.is_absolute():
        return err("INVALID_ARGUMENT")
    if not 0 < timeout_seconds <= 60:
        return err("INVALID_ARGUMENT")
    if max_paths <= 0:
        return err("INVALID_ARGUMENT")

    code, output, problem = _run(root, ["git", "rev-parse", "--verify", "HEAD"], timeout_seconds)
    if problem is not None:
        return ok(GitState(False, None, None, None, (), False, problem))
    if code != 0:
        return ok(GitState(False, None, None, None, (), False, "not_a_repository"))
    head = output.decode("ascii", errors="replace").strip()
    if not _HEAD.match(head):
        return ok(GitState(False, None, None, None, (), False, "invalid_output"))

    branch_code, branch_output, _branch_problem = _run(
        root, ["git", "symbolic-ref", "--short", "-q", "HEAD"], timeout_seconds
    )
    branch = branch_output.decode("utf-8", errors="replace").strip() if branch_code == 0 else None
    changed, status_ok, truncated = _probe_paths(root, timeout_seconds, max_paths)
    if not status_ok:
        return ok(GitState(True, head, branch, None, (), True, "invalid_output"))
    return ok(
        GitState(
            available=True,
            head=head,
            branch=branch or None,
            dirty=bool(changed) or truncated,
            changed_paths=changed,
            truncated=truncated,
            reason="output_truncated" if truncated else None,
        )
    )
