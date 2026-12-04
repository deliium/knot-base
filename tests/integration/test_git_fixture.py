from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

from tests.conftest import copy_fixture, file_hashes

from knot_base.domain.results import Ok
from knot_base.runtime.doctor import inspect
from knot_base.runtime.paths import identify_vault

GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    "GIT_AUTHOR_DATE": "2026-12-04T00:00:00+0000",
    "GIT_COMMITTER_DATE": "2026-12-04T00:00:00+0000",
}


def git(args: list[str], cwd: Path, extra: dict[str, str] | None = None) -> str:
    environment = {**os.environ, **GIT_ENV, **(extra or {})}
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )
    if completed.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed with {completed.returncode}: {completed.stderr}")
    return completed.stdout.strip()


def validate_remote(url: str) -> bool:
    return url.startswith("file://") or (Path(url).is_absolute() and "://" not in url)


def init_seed(checkout: Path) -> None:
    git(["-c", "init.defaultBranch=main", "init", "-q"], checkout)
    git(["config", "user.name", "Fixture"], checkout)
    git(["config", "user.email", "fixture@example.invalid"], checkout)
    git(["add", "-A"], checkout)
    git(["commit", "-q", "-m", "fixture seed"], checkout)


def make_remote(tmp_path: Path) -> tuple[Path, Path, Path]:
    seed = tmp_path / "seed"
    copy_fixture(seed)
    init_seed(seed)

    bare = tmp_path / "remote.git"
    git(["init", "-q", "--bare", str(bare)], tmp_path)
    if not validate_remote(str(bare)):
        raise AssertionError("remote must be a local absolute path")
    git(
        ["--git-dir", str(bare), "fetch", "--no-tags", str(seed), "refs/heads/main:refs/heads/main"],
        seed,
    )
    for clone_name in ("clone-a", "clone-b"):
        git(
            ["clone", "-q", "--no-local", "--single-branch", "--branch", "main", str(bare), str(tmp_path / clone_name)],
            tmp_path,
        )
    return seed, bare, tmp_path / "clone-a"


def test_two_clones_share_identity_but_not_local_fingerprints(
    tmp_path: Path, vault_manifest: dict[str, object], deterministic_env: dict[str, str]
) -> None:
    _, _, clone_a = make_remote(tmp_path)
    clone_b = tmp_path / "clone-b"
    expected = {path: meta["sha256"] for path, meta in vault_manifest["files"].items()}  # type: ignore[index,union-attr]

    assert file_hashes(clone_a, exclude={".git"}) == expected
    assert file_hashes(clone_b, exclude={".git"}) == expected

    head_a = git(["rev-parse", "HEAD"], clone_a)
    head_b = git(["rev-parse", "HEAD"], clone_b)
    assert head_a == head_b
    assert git(["for-each-ref", "--format=%(refname)", "refs/heads"], clone_a) == "refs/heads/main"
    assert git(["for-each-ref", "--format=%(refname)", "refs/heads"], clone_b) == "refs/heads/main"

    identity_a = identify_vault(clone_a)
    identity_b = identify_vault(clone_b)
    assert isinstance(identity_a, Ok) and isinstance(identity_b, Ok)
    assert identity_a.value.fingerprint != identity_b.value.fingerprint
    assert identity_a.value.inode != identity_b.value.inode

    original = (
        clone_a
        / ".knowledge"
        / "originals"
        / "sha256"
        / ("6a1860f572f50b7297fa2d185ce052c9287d73ae2368a0bfee5b3d6fead64118")
    )
    assert original.read_bytes() == b"Atlas source\r\nLine one\r\nLine two\r\n"
    assert hashlib.sha256((clone_a / "assets" / "specimen.png").read_bytes()).hexdigest() == (
        "2aa4fa20701cdd6d8d56046069001186b5267e3ee7d0ef618ad2f4a683723e11"
    )


def test_diagnostics_leave_clone_bytes_unchanged(
    tmp_path: Path, vault_manifest: dict[str, object], deterministic_env: dict[str, str]
) -> None:
    _, _, clone_a = make_remote(tmp_path)
    before = file_hashes(clone_a, exclude={".git"})
    home = Path(deterministic_env["HOME"])
    report = inspect(deterministic_env, home, clone_a, "linux")
    assert report.ok
    assert report.error_code is None
    assert file_hashes(clone_a, exclude={".git"}) == before
    expected = {path: meta["sha256"] for path, meta in vault_manifest["files"].items()}  # type: ignore[index,union-attr]
    assert before == expected


def test_network_git_protocol_is_rejected(tmp_path: Path) -> None:
    assert validate_remote(str(tmp_path / "remote.git"))
    assert validate_remote(f"file://{tmp_path}/remote.git")
    assert not validate_remote("https://example.invalid/repo.git")
    assert not validate_remote("ssh://example.invalid/repo.git")


def test_legacy_fixtures_are_identity_findings(tmp_path: Path) -> None:
    legacy = Path(__file__).parents[1] / "fixtures" / "legacy"
    contents = {path.name: path.read_text(encoding="utf-8") for path in legacy.glob("*.md")}
    assert "id:" not in contents["MissingId.md"]
    assert "id: note-alpha" in contents["NonUuid.md"]
    duplicate_ids = [
        line.split(":", 1)[1].strip()
        for name in ("DuplicateA.md", "DuplicateB.md")
        for line in contents[name].splitlines()
        if line.startswith("id:")
    ]
    assert len(duplicate_ids) == 2
    assert duplicate_ids[0] == duplicate_ids[1]
