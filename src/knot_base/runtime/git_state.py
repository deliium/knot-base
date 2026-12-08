"""Bounded, read-only Git probes.

Only fixed read-only verbs are invoked. Optional locks are disabled so the index is not
refreshed, and the environment is sanitized of prompt/proxy behaviour.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from knot_base.domain.git import GitApplyObservation, GitState
from knot_base.domain.identity import ContentHash, VaultRelativePath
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


_MAX_APPLY_STATUS_BYTES = 8 * 1024 * 1024
_OPERATION_MARKERS = (
    "MERGE_HEAD",
    "CHERRY_PICK_HEAD",
    "REVERT_HEAD",
    "BISECT_LOG",
    "index.lock",
    "rebase-merge",
    "rebase-apply",
    "sequencer",
)


def probe_apply_git(root: Path, root_fd: int, *, timeout_seconds: float = 10.0) -> Result[GitApplyObservation]:
    """Strict, read-only Git observation for apply preflight."""

    if not isinstance(root, Path) or not root.is_absolute():
        return err("INVALID_ARGUMENT")
    metadata = os.fstat(root_fd)
    code, output, problem = _run(root, ["git", "rev-parse", "--show-toplevel"], timeout_seconds)
    if problem is not None or code != 0:
        return err("GIT_CONFLICT")
    top = Path(output.decode("utf-8", errors="replace").strip())
    try:
        top_metadata = top.stat()
    except OSError:
        return err("GIT_CONFLICT")
    if top_metadata.st_dev != metadata.st_dev or top_metadata.st_ino != metadata.st_ino:
        return err("GIT_CONFLICT")

    code, output, _problem = _run(root, ["git", "rev-parse", "--is-inside-work-tree"], timeout_seconds)
    if code != 0 or output.strip() != b"true":
        return err("GIT_CONFLICT")
    code, output, _problem = _run(root, ["git", "symbolic-ref", "--short", "-q", "HEAD"], timeout_seconds)
    branch = output.decode("utf-8", errors="replace").strip() if code == 0 else ""
    if branch != "main":
        return err("GIT_CONFLICT")
    code, output, _problem = _run(root, ["git", "rev-parse", "--verify", "HEAD"], timeout_seconds)
    head = output.decode("ascii", errors="replace").strip()
    if code != 0 or not _HEAD.match(head):
        return err("GIT_CONFLICT")

    code, output, _problem = _run(root, ["git", "rev-parse", "--absolute-git-dir"], timeout_seconds)
    if code != 0:
        return err("GIT_CONFLICT")
    git_dir = Path(output.decode("utf-8", errors="replace").strip())
    try:
        git_metadata = git_dir.stat()
    except OSError:
        return err("GIT_CONFLICT")
    if not git_dir.is_dir():
        return err("GIT_CONFLICT")
    code, output, _problem = _run(root, ["git", "rev-parse", "--git-common-dir"], timeout_seconds)
    if code != 0:
        return err("GIT_CONFLICT")
    common_dir = Path(output.decode("utf-8", errors="replace").strip())
    if not common_dir.is_absolute():
        common_dir = root / common_dir
    try:
        if common_dir.resolve() != git_dir.resolve():
            return err("GIT_CONFLICT")
    except OSError:
        return err("GIT_CONFLICT")
    code, output, _problem = _run(root, ["git", "rev-parse", "--show-superproject-working-tree"], timeout_seconds)
    if code != 0 or output.strip():
        return err("GIT_CONFLICT")
    for key in (
        "core.sparseCheckout",
        "index.sparse",
        "core.splitIndex",
        "core.fsmonitor",
    ):
        code, output, _problem = _run(root, ["git", "config", "--local", "--bool", key], timeout_seconds)
        if code == 0 and output.strip() == b"true":
            return err("GIT_CONFLICT")
    for pattern in (
        r"^filter\..*\.(" + "cl" + "ean" + r"|smudge|process)$",
        r"^diff\..*\.command$",
        r"^merge\..*\.driver$",
    ):
        code, output, _problem = _run(root, ["git", "config", "--local", "--get-regexp", pattern], timeout_seconds)
        if code == 0 and output.strip():
            return err("GIT_CONFLICT")
    markers = tuple(name for name in _OPERATION_MARKERS if (git_dir / name).exists())
    if markers:
        return err("GIT_CONFLICT")

    code, output, _problem = _run(root, ["git", "rev-parse", "--git-path", "index"], timeout_seconds)
    if code != 0:
        return err("GIT_CONFLICT")
    index_path = Path(output.decode("utf-8", errors="replace").strip())
    if not index_path.is_absolute():
        index_path = root / index_path
    try:
        index_bytes = index_path.read_bytes()
    except OSError:
        return err("GIT_CONFLICT")
    index_digest = ContentHash.of_bytes(index_bytes)

    code, output, _problem = _run(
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
        timeout_seconds,
    )
    if code != 0 or len(output) > _MAX_APPLY_STATUS_BYTES:
        return err("GIT_CONFLICT")
    statuses: list[tuple[str, VaultRelativePath]] = []
    records = output.split(b"\x00")
    index = 0
    while index < len(records):
        record = records[index]
        index += 1
        if not record:
            continue
        if len(record) < 4:
            return err("GIT_CONFLICT")
        status = record[:2].decode("ascii", errors="replace")
        if any(character not in " MADRCU?!" for character in status):
            return err("GIT_CONFLICT")
        if "U" in status or status in {"AA", "DD"}:
            return err("GIT_CONFLICT")
        try:
            path = VaultRelativePath(os.fsdecode(record[3:]))
        except ValueError:
            return err("UNSAFE_PATH")
        statuses.append((status, path))
        if status[0] in {"R", "C"} and index < len(records):
            index += 1
    try:
        after_index = index_path.read_bytes()
    except OSError:
        return err("GIT_CONFLICT")
    if ContentHash.of_bytes(after_index) != index_digest:
        return err("GIT_CONFLICT")
    statuses.sort(key=lambda item: (item[1].value, item[0]))
    payload = {
        "head": head,
        "index": index_digest.value,
        "statuses": [[status, path.value] for status, path in statuses],
    }
    checkpoint = ContentHash(
        hashlib.sha256(
            b"knot-base:git-checkpoint:v1\x00"
            + json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
    )
    return ok(
        GitApplyObservation(
            head=head,
            branch=branch,
            index_digest=index_digest,
            statuses=tuple(statuses),
            is_pristine=not statuses,
            git_root_device=git_metadata.st_dev,
            git_root_inode=git_metadata.st_ino,
            operation_markers=markers,
            checkpoint_digest=checkpoint,
        )
    )


def git_toplevel(root: Path, *, timeout_seconds: float = 10.0) -> Result[Path | None]:
    """Return the repository top level for ``root`` without mutating Git state."""

    if not isinstance(root, Path) or not root.is_absolute():
        return err("INVALID_ARGUMENT")
    if not 0 < timeout_seconds <= 60:
        return err("INVALID_ARGUMENT")
    code, output, problem = _run(
        root,
        ["git", "--no-optional-locks", "rev-parse", "--show-toplevel"],
        timeout_seconds,
    )
    if problem is not None:
        return err("UNAVAILABLE")
    if code != 0:
        return ok(None)
    decoded = os.fsdecode(output.rstrip(b"\r\n"))
    if not decoded:
        return err("UNAVAILABLE")
    return ok(Path(decoded))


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
