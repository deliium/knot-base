from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
from pathlib import Path
from unittest import mock

from tests.compiler_support import ATLAS_ID, COMPILER_VAULT
from tests.retrieval_support import hashes

from knot_base import cli
from knot_base.domain.results import Ok, err
from knot_base.domain.reviews import ReviewConfirmation


class _FakeGateway:
    def confirm(self, projection, *, mode="approve", acknowledgement_tokens=None):  # type: ignore[no-untyped-def]
        del mode, acknowledgement_tokens
        return Ok(ReviewConfirmation(True, "challenge", projection.acknowledgements, "test-operator"))


class _RefusingGateway:
    def confirm(self, projection, *, mode="approve", acknowledgement_tokens=None):  # type: ignore[no-untyped-def]
        del projection, mode, acknowledgement_tokens
        return err("APPROVAL_REQUIRED")


def _env(home: Path) -> dict[str, str]:
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "XDG_DATA_HOME": str(home / "data"),
        "XDG_STATE_HOME": str(home / "state"),
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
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


def _vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    shutil.copytree(COMPILER_VAULT, root)
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}
    subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q"], cwd=root, check=True, env=environment)
    subprocess.run(["git", "add", "."], cwd=root, check=True, env=environment)
    subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"],
        cwd=root,
        check=True,
        env=environment,
    )
    return root


def _apply(gateway: type) -> contextlib.AbstractContextManager[object]:
    return mock.patch.object(cli, "TerminalReviewGateway", gateway)


def test_rich_article_stage_review_apply_and_fresh_xdg_repeat(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env = _env(home)
    vault = _vault(tmp_path)

    assert invoke(["index", "build", "--vault", str(vault), "--json"], env)[0] == 0
    code, stdout, stderr = invoke(
        ["compile", "stage", "--vault", str(vault), "--note", str(ATLAS_ID), "--json", "--synthetic"],
        env,
    )
    assert code == 0, stderr
    drafted = json.loads(stdout)["result"]
    assert drafted["status"] == "draft"
    assert drafted["proposal_id"] and drafted["version"] == 1
    created = [item for item in drafted["operations"] if item["kind"] == "create"]
    assert len(created) >= 2
    metadata = [item for item in drafted["operations"] if item["kind"] == "publish_metadata"]
    assert metadata, "materialization lineage must be part of the reviewed change set"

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
            str(vault),
            "--json",
        ],
        env,
    )
    assert code == 0, stderr
    review = json.loads(stdout)["result"]
    assert review["digest"]
    assert len(review["scope"]) >= len(created)

    with _apply(_FakeGateway):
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
                str(vault),
                "--json",
            ],
            env,
        )
        assert code == 0, stderr
        code, stdout, stderr = invoke(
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
                str(vault),
                "--json",
            ],
            env,
        )
        assert code == 0, (stdout, stderr)
        assert json.loads(stdout)["result"]["status"] == "applied"

    lineage = [path for path in (vault / ".knowledge").rglob("*.json")]
    assert lineage, "applied materialization records must be canonical"
    kinds = {path.parent.name for path in lineage}
    assert {"sources", "evidence", "transformations", "events"} <= kinds
    child_paths = [vault / item["target"] for item in created]
    assert all(path.exists() for path in child_paths)
    source_after = (vault / "atlas.md").read_bytes()

    code, stdout, stderr = invoke(["index", "refresh", "--vault", str(vault), "--json"], env)
    assert code == 0, stderr
    refreshed = json.loads(stdout)
    assert refreshed["command"] == "index_refresh"
    assert refreshed["result"]["rebuilt"] is False
    assert refreshed["result"]["scanned"] >= 1

    fresh = tmp_path / "fresh-home"
    fresh.mkdir()
    fresh_env = _env(fresh)
    assert invoke(["index", "build", "--vault", str(vault), "--json"], fresh_env)[0] == 0
    with mock.patch.object(cli, "TerminalReviewGateway", _FakeGateway):
        code, stdout, stderr = invoke(
            ["compile", "stage", "--vault", str(vault), "--note", str(ATLAS_ID), "--json", "--synthetic"],
            fresh_env,
        )
    assert code == 0, stderr
    repeated = json.loads(stdout)["result"]
    assert repeated["status"] == "no_changes"
    assert repeated["operations"] == []
    assert (vault / "atlas.md").read_bytes() == source_after
    assert all(path.exists() for path in child_paths)


def test_rich_workflow_refusal_leaves_the_vault_untouched(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env = _env(home)
    vault = _vault(tmp_path)
    before = hashes(vault)

    assert invoke(["index", "build", "--vault", str(vault), "--json"], env)[0] == 0
    code, stdout, stderr = invoke(
        ["compile", "stage", "--vault", str(vault), "--note", str(ATLAS_ID), "--json", "--synthetic"],
        env,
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
            str(vault),
            "--json",
        ],
        env,
    )
    assert code == 0, stderr
    review = json.loads(stdout)["result"]
    assert hashes(vault) == before

    with mock.patch.object(cli, "TerminalReviewGateway", _RefusingGateway):
        code, stdout, _stderr = invoke(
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
                str(vault),
                "--json",
            ],
            env,
        )
    assert code != 0
    assert json.loads(stdout)["error"]["code"] == "APPROVAL_REQUIRED"
    assert hashes(vault) == before
    assert not (vault / ".knowledge").exists()
