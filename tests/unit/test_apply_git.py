from __future__ import annotations

import os
import subprocess
from pathlib import Path

from knot_base.domain.results import Err, Ok
from knot_base.runtime.git_state import probe_apply_git


def git(root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "t@example.test",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "t@example.test",
        },
    )
    return completed.stdout.strip()


def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "a.md").write_text("# A\n", encoding="utf-8")
    git(root, "add", "a.md")
    git(root, "commit", "-qm", "initial")
    return root


def test_clean_main_checkout_is_accepted(tmp_path: Path) -> None:
    root = repo(tmp_path)
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        result = probe_apply_git(root, descriptor)
    finally:
        os.close(descriptor)
    assert isinstance(result, Ok), result
    assert result.value.is_pristine is True
    assert result.value.branch == "main"
    assert result.value.operation_markers == ()


def test_dirty_and_untracked_paths_are_visible(tmp_path: Path) -> None:
    root = repo(tmp_path)
    (root / "a.md").write_text("# A changed\n", encoding="utf-8")
    (root / "new.md").write_text("# New\n", encoding="utf-8")
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        result = probe_apply_git(root, descriptor)
    finally:
        os.close(descriptor)
    assert isinstance(result, Ok)
    paths = {path.value for path in result.value.changed_paths()}
    assert {"a.md", "new.md"} <= paths


def test_conflict_detached_and_non_main_are_refused(tmp_path: Path) -> None:
    root = repo(tmp_path)
    git(root, "checkout", "-qb", "other")
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        assert isinstance(probe_apply_git(root, descriptor), Err)
    finally:
        os.close(descriptor)
    git(root, "checkout", "-q", "main")
    git(root, "checkout", "-q", "--detach")
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        assert isinstance(probe_apply_git(root, descriptor), Err)
    finally:
        os.close(descriptor)


def test_operation_marker_blocks(tmp_path: Path) -> None:
    root = repo(tmp_path)
    git_dir = Path(git(root, "rev-parse", "--absolute-git-dir"))
    (git_dir / "MERGE_HEAD").write_text("0" * 40, encoding="ascii")
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        assert isinstance(probe_apply_git(root, descriptor), Err)
    finally:
        os.close(descriptor)
