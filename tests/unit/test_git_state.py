from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from unittest import mock

from knot_base.adapters.derived_store import DerivedStore
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.note_reader import VaultNoteReader
from knot_base.adapters.vault_scan import FileSystemVaultInventoryProvider
from knot_base.application.structure import StructureScanRequest, scan_structure
from knot_base.domain.git import GitState, intersects_paths
from knot_base.domain.identity import VaultFingerprint, VaultRelativePath
from knot_base.domain.results import Err, Ok
from knot_base.domain.vault import InventoryRules
from knot_base.runtime.git_state import probe_git


def git(root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "t@example.test",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "t@example.test",
        },
    )
    return completed.stdout


def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    (root / "a.md").write_text("# A\n", encoding="utf-8")
    git(root, "add", "a.md")
    git(root, "commit", "-m", "initial")
    return root


def test_clean_repository_probe(tmp_path: Path) -> None:
    root = repo(tmp_path)
    result = probe_git(root)
    assert isinstance(result, Ok)
    state = result.value
    assert state.available is True
    assert state.dirty is False
    assert state.head == git(root, "rev-parse", "HEAD").strip()
    assert state.branch == "main"


def test_dirty_and_unicode_paths(tmp_path: Path) -> None:
    root = repo(tmp_path)
    (root / "Журнал.md").write_text("# Ж\n", encoding="utf-8")
    (root / "a.md").write_text("# A changed\n", encoding="utf-8")
    result = probe_git(root)
    assert isinstance(result, Ok)
    state = result.value
    assert state.dirty is True
    assert VaultRelativePath("Журнал.md") in state.changed_paths
    assert VaultRelativePath("a.md") in state.changed_paths


def test_missing_git_and_not_a_repository(tmp_path: Path) -> None:
    with mock.patch.dict(os.environ, {"PATH": "/nonexistent"}):
        missing = probe_git(tmp_path)
    assert isinstance(missing, Ok)
    assert missing.value.available is False
    assert missing.value.reason == "git_missing"

    plain = tmp_path / "plain"
    plain.mkdir()
    not_repo = probe_git(plain)
    assert isinstance(not_repo, Ok)
    assert not_repo.value.available is False
    assert not_repo.value.reason == "not_a_repository"


def test_probe_does_not_refresh_the_index(tmp_path: Path) -> None:
    root = repo(tmp_path)
    index = root / ".git" / "index"
    before = (hashlib.sha256(index.read_bytes()).hexdigest(), index.stat().st_mtime_ns)
    probe_git(root)
    after = (hashlib.sha256(index.read_bytes()).hexdigest(), index.stat().st_mtime_ns)
    assert after == before


def test_probe_uses_only_read_only_verbs() -> None:
    source = Path("src/knot_base/runtime/git_state.py").read_text(encoding="utf-8")
    for forbidden in ("reset", "clean", "checkout", "push", "commit", "add "):
        assert forbidden not in source


def test_intersections() -> None:
    state = GitState(True, "a" * 40, "main", True, (VaultRelativePath("a.md"),))
    assert intersects_paths(state, (VaultRelativePath("a.md"),)) is True
    assert intersects_paths(state, (VaultRelativePath("b.md"),)) is False


class SequenceProbe:
    def __init__(self, states: list[GitState]) -> None:
        self._states = states

    def probe(self, root: Path) -> Ok[GitState]:
        del root
        return Ok(self._states.pop(0))


def test_head_change_between_probes_is_stale(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("---\nid: 65f2f872-b9f1-4e31-81d1-51328562b089\n---\n# A\n", encoding="utf-8")
    inventory = FileSystemVaultInventoryProvider().scan(vault, InventoryRules())
    assert isinstance(inventory, Ok)
    probe = SequenceProbe(
        [
            GitState(True, "a" * 40, "main", False, ()),
            GitState(True, "b" * 40, "main", False, ()),
        ]
    )
    request = StructureScanRequest(
        VaultFingerprint("c" * 64),
        inventory.value,
        VaultNoteReader(vault),
        ObsidianMarkdownParser(),
        DerivedStore(tmp_path / "cache"),
        vault_root=vault,
        git_probe=probe,
    )
    result = scan_structure(request)
    assert isinstance(result, Err)
    assert result.error.code == "STALE_REVISION"
