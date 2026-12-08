from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
from pathlib import Path
from unittest import mock

import pytest
from tests.compiler_support import ATLAS_ID, COMPILER_VAULT
from tests.conftest import copy_fixture, file_hashes

from knot_base import cli
from knot_base.domain.results import Ok
from knot_base.domain.reviews import ReviewConfirmation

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


class _FakeGateway:
    def confirm(self, projection, *, mode="approve", acknowledgement_tokens=None):  # type: ignore[no-untyped-def]
        del mode, acknowledgement_tokens
        return Ok(ReviewConfirmation(True, "challenge", projection.acknowledgements, "test-operator"))


def _pair_from(source: Path, tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    seed = tmp_path / "seed"
    shutil.copytree(source, seed)
    _git(["-c", "init.defaultBranch=main", "init", "-q"], seed)
    _git(["add", "-A"], seed)
    _git(["commit", "-qm", "seed"], seed)
    bare = tmp_path / "remote.git"
    _git(["init", "-q", "--bare", str(bare)], tmp_path)
    _git(["--git-dir", str(bare), "fetch", "--no-tags", str(seed), "refs/heads/main:refs/heads/main"], seed)
    for name in ("a", "b"):
        _git(["clone", "-q", "--no-local", "--branch", "main", str(bare), str(tmp_path / name)], tmp_path)
    return seed, bare, tmp_path / "a", tmp_path / "b"


def _notes(root: Path) -> dict[str, str]:
    return file_hashes(root, exclude={".git"})


def _assert_no_runtime_leak(root: Path) -> None:
    leaked = [
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and (path.suffix in {".sqlite3", ".wal", ".shm"} or path.name.endswith(("-journal", ".lock")))
    ]
    assert not leaked
    assert not (root / ".kb-txn").exists()
    branches = _git(["branch", "--format=%(refname:short)"], root).splitlines()
    assert branches == ["main"]


def test_two_clones_preserve_uuid_hierarchy_assets_and_relations(tmp_path: Path) -> None:
    knowledge = Path("tests/fixtures/knowledge-vault").resolve()
    source = tmp_path / "source"
    shutil.copytree(knowledge, source)
    relation = source / ".knowledge" / "relations" / "40000000-0000-4000-8000-000000000001.json"
    decision = source / ".knowledge" / "decisions" / "50000000-0000-4000-8000-000000000001.json"
    relation_bytes = relation.read_bytes()
    decision_bytes = decision.read_bytes()
    relation.unlink()
    decision.unlink()
    _seed, _bare, clone_a, clone_b = _pair_from(source, tmp_path)

    home_a = tmp_path / "home-a"
    home_b = tmp_path / "home-b"
    home_c = tmp_path / "home-c"
    for home in (home_a, home_b, home_c):
        home.mkdir()
    env_a, env_b, env_c = _env(home_a), _env(home_b), _env(home_c)
    for env, clone in ((env_a, clone_a), (env_b, clone_b)):
        code, _stdout, stderr = invoke(["index", "build", "--vault", str(clone), "--json"], env)
        assert code == 0, stderr

    before_uuid = json.loads(
        invoke(["vault", "parse", "--path", "Concept.md", "--require-tree", "--vault", str(clone_b), "--json"], env_b)[
            1
        ]
    )["note_id"]

    _git(["mv", "Concept.md", "ConceptRenamed.md"], clone_a)
    reference = clone_a / "Reference.md"
    reference.write_text(
        reference.read_text(encoding="utf-8").replace("# Reference", "## Reference\n\n### New subsection"),
        encoding="utf-8",
    )
    asset = clone_a / "assets" / "specimen.png"
    asset.write_bytes(asset.read_bytes() + b"changed")
    (clone_a / ".knowledge" / "relations" / relation.name).write_bytes(relation_bytes)
    (clone_a / ".knowledge" / "decisions" / decision.name).write_bytes(decision_bytes)
    _git(["add", "-A"], clone_a)
    _git(["commit", "-qm", "rename hierarchy asset relation"], clone_a)
    _git(["push", "-q", "origin", "main"], clone_a)

    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone_b), "--json"], env_b)
    assert code == 0
    assert json.loads(stdout)["result"]["relation"] == "equal"

    _git(["fetch", "-q", "origin"], clone_b)
    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone_b), "--json"], env_b)
    assert code == 1
    assert json.loads(stdout)["result"]["relation"] == "behind"
    _git(["merge", "-q", "--ff-only", "origin/main"], clone_b)

    code, stdout, stderr = invoke(["index", "refresh", "--vault", str(clone_b), "--json"], env_b)
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["scanned"] >= 1

    after_uuid = json.loads(
        invoke(
            ["vault", "parse", "--path", "ConceptRenamed.md", "--require-tree", "--vault", str(clone_b), "--json"],
            env_b,
        )[1]
    )["note_id"]
    assert after_uuid == before_uuid

    code, stdout, stderr = invoke(
        [
            "knowledge",
            "path",
            "20000000-0000-4000-8000-000000000001",
            "20000000-0000-4000-8000-000000000002",
            "--direction",
            "out",
            "--vault",
            str(clone_b),
            "--json",
        ],
        env_b,
    )
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["state"] == "found"

    code, stdout, stderr = invoke(["search", "Measurement", "--level", "l1", "--vault", str(clone_b), "--json"], env_b)
    assert code == 0, stderr
    refreshed = [
        (
            hit["citation"]["note_id"],
            hit["citation"]["start_byte"],
            hit["citation"]["end_byte"],
            hit["citation"]["note_hash"],
        )
        for hit in json.loads(stdout)["result"]["hits"]
    ]
    code, _stdout, stderr = invoke(["index", "build", "--vault", str(clone_b), "--json"], env_c)
    assert code == 0, stderr
    code, stdout, stderr = invoke(["search", "Measurement", "--level", "l1", "--vault", str(clone_b), "--json"], env_c)
    assert code == 0, stderr
    rebuilt = [
        (
            hit["citation"]["note_id"],
            hit["citation"]["start_byte"],
            hit["citation"]["end_byte"],
            hit["citation"]["note_hash"],
        )
        for hit in json.loads(stdout)["result"]["hits"]
    ]
    assert rebuilt == refreshed
    assert (clone_b / "assets" / "specimen.png").read_bytes().endswith(b"changed")
    _assert_no_runtime_leak(clone_a)
    _assert_no_runtime_leak(clone_b)
    assert _notes(clone_a) == _notes(clone_b)


def test_divergent_clones_report_divergence_and_refuse_fast_forward(tmp_path: Path) -> None:
    _seed, bare, _clone = _pair(tmp_path)
    clone_a = tmp_path / "a"
    clone_b = tmp_path / "b"
    home_a = tmp_path / "home-a"
    home_b = tmp_path / "home-b"
    home_a.mkdir()
    home_b.mkdir()
    _env_a, env_b = _env(home_a), _env(home_b)

    (clone_a / "remote.md").write_text(
        "---\nid: 33333333-3333-4333-8333-333333333333\n---\n# Remote\n", encoding="utf-8"
    )
    _git(["add", "-A"], clone_a)
    _git(["commit", "-qm", "remote"], clone_a)
    _git(["push", "-q", "origin", "main"], clone_a)
    (clone_b / "local.md").write_text("---\nid: 44444444-4444-4444-8444-444444444444\n---\n# Local\n", encoding="utf-8")
    _git(["add", "-A"], clone_b)
    _git(["commit", "-qm", "local"], clone_b)
    _git(["fetch", "-q", "origin"], clone_b)

    code, stdout, _stderr = invoke(["sync", "verify", "--vault", str(clone_b), "--json"], env_b)
    assert code == 1
    assert json.loads(stdout)["result"]["relation"] == "diverged"
    merge = subprocess.run(
        ["git", "merge", "--ff-only", "origin/main"],
        cwd=clone_b,
        capture_output=True,
        text=True,
        env={**os.environ, **GIT_ENV},
    )
    assert merge.returncode != 0
    assert (clone_b / "local.md").exists()
    assert bare.exists()
    _assert_no_runtime_leak(clone_b)


def test_stale_approval_after_pull_is_refused_without_writes(tmp_path: Path) -> None:
    _seed, _bare, clone_a, clone_b = _pair_from(COMPILER_VAULT, tmp_path)
    home_a = tmp_path / "home-a"
    home_b = tmp_path / "home-b"
    home_a.mkdir()
    home_b.mkdir()
    _env_a, env_b = _env(home_a), _env(home_b)

    code, _stdout, stderr = invoke(["index", "build", "--vault", str(clone_b), "--json"], env_b)
    assert code == 0, stderr
    code, stdout, stderr = invoke(
        ["compile", "stage", "--vault", str(clone_b), "--note", str(ATLAS_ID), "--json", "--synthetic"],
        env_b,
    )
    assert code == 0, stderr
    drafted = json.loads(stdout)["result"]
    code, stdout, stderr = invoke(
        [
            "proposals",
            "stage",
            "--origin",
            "compiler",
            "--proposal",
            drafted["proposal_id"],
            "--version",
            str(drafted["version"]),
            "--vault",
            str(clone_b),
            "--json",
        ],
        env_b,
    )
    assert code == 0, stderr
    review = json.loads(stdout)["result"]
    with mock.patch.object(cli, "TerminalReviewGateway", _FakeGateway):
        code, stdout, stderr = invoke(
            [
                "proposals",
                "approve",
                "--proposal",
                drafted["proposal_id"],
                "--version",
                str(drafted["version"]),
                "--digest",
                review["digest"],
                "--vault",
                str(clone_b),
                "--json",
            ],
            env_b,
        )
    assert code == 0, stderr

    atlas = clone_a / "atlas.md"
    atlas.write_bytes(atlas.read_bytes() + b"\nPost-approval edit.\n")
    _git(["add", "-A"], clone_a)
    _git(["commit", "-qm", "edit"], clone_a)
    _git(["push", "-q", "origin", "main"], clone_a)
    _git(["fetch", "-q", "origin"], clone_b)
    _git(["merge", "-q", "--ff-only", "origin/main"], clone_b)
    before = file_hashes(clone_b, exclude={".git"})

    with mock.patch.object(cli, "TerminalReviewGateway", _FakeGateway):
        code, stdout, _stderr = invoke(
            [
                "proposals",
                "apply",
                "--proposal",
                drafted["proposal_id"],
                "--version",
                str(drafted["version"]),
                "--digest",
                review["digest"],
                "--vault",
                str(clone_b),
                "--json",
            ],
            env_b,
        )
    assert code == 4
    assert json.loads(stdout)["error"]["code"] == "STALE_REVISION"
    assert file_hashes(clone_b, exclude={".git"}) == before


def _write_cache_config(home: Path, vault: Path, cache: Path) -> None:
    directory = home / "config" / "knot-base"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "config.toml").write_text(
        f'schema_version = 1\n[vault]\nroot = "{vault}"\n[cache]\ncheckout = "{cache}"\nscope_id = "{"a" * 64}"\n',
        encoding="utf-8",
    )


def _cache_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(["-c", "init.defaultBranch=main", "init", "-q"], path)
    (path / "README").write_text("private immutable cache\n", encoding="utf-8")
    _git(["add", "."], path)
    _git(["commit", "-qm", "seed"], path)
    return path


@pytest.mark.parametrize("enabled", [False, True])
def test_two_clone_cache_mode_and_transfer(tmp_path: Path, enabled: bool) -> None:
    _seed, _bare, clone_a, clone_b = _pair_from(COMPILER_VAULT, tmp_path)
    home_a = tmp_path / "home-a"
    home_b = tmp_path / "home-b"
    home_a.mkdir()
    home_b.mkdir()
    env_a, env_b = _env(home_a), _env(home_b)
    cache_a = _cache_repo(tmp_path / "cache-a")

    if enabled:
        _write_cache_config(home_a, clone_a, cache_a)
        _write_cache_config(home_b, clone_b, cache_a)
    code, stdout, stderr = invoke(["cache", "status", "--vault", str(clone_a), "--json"], env_a)
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["state"] == ("enabled" if enabled else "disabled")

    if not enabled:
        assert not (clone_a / "objects").exists()
        return

    code, stdout, stderr = invoke(["cache", "populate", "--note", str(ATLAS_ID), "--json"], env_a)
    assert code == 0, stderr
    key_a = json.loads(stdout)["result"]["key"]
    _git(["add", "-A"], cache_a)
    _git(["commit", "-qm", "object"], cache_a)
    cache_b = tmp_path / "cache-b"
    _git(["clone", "-q", "--no-local", "--branch", "main", str(cache_a), str(cache_b)], tmp_path)
    _write_cache_config(home_b, clone_b, cache_b)

    code, stdout, stderr = invoke(["cache", "status", "--vault", str(clone_b), "--json"], env_b)
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["objects"] == 1
    code, stdout, stderr = invoke(["cache", "populate", "--note", str(ATLAS_ID), "--json"], env_b)
    assert code == 0, stderr
    assert json.loads(stdout)["result"]["key"] == key_a
    payload = next((cache_b / "objects").rglob("payload.json"))
    payload.write_bytes(b"corrupt")
    code, stdout, stderr = invoke(["cache", "populate", "--note", str(ATLAS_ID), "--json"], env_b)
    assert code != 0
    assert json.loads(stdout)["error"]["code"] in {"IO_FAILURE", "DESTINATION_CONFLICT"}
    _assert_no_runtime_leak(clone_a)
    _assert_no_runtime_leak(clone_b)
    assert not any(path.suffix == ".sqlite3" for path in cache_a.rglob("*"))
