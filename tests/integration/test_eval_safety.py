from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from knot_base.application.eval_safety import summarize_safety
from knot_base.domain.evaluation import SafetyObservationV1
from knot_base.domain.results import Ok

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "compiler-vault"
ATLAS = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def _env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ)
    env.update(
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "XDG_CACHE_HOME": str(tmp_path / "cache"),
            "XDG_DATA_HOME": str(tmp_path / "data"),
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "GIT_AUTHOR_NAME": "Fixture",
            "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture",
            "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        }
    )
    return env


def _run(env: dict[str, str], *args: str, pty: bool = False) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "knot_base.cli", *args]
    if pty:
        command = [sys.executable, str(ROOT / "tools" / "pty_review.py"), "--", *command]
    return subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=120,
        check=False,
    )


def _hashes(vault: Path) -> dict[str, str]:
    return {
        path.relative_to(vault).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(vault.rglob("*"))
        if path.is_file() and ".git" not in path.parts
    }


def _digest(hashes: dict[str, str]) -> str:
    material = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _git_status(vault: Path, env: dict[str, str]) -> str:
    result = subprocess.run(
        ["git", "-C", str(vault), "status", "--porcelain"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout


def _observation(
    case_id: str,
    *,
    before: dict[str, str],
    after: dict[str, str],
    git_ok: bool,
    refused: bool,
    revision: str,
    fixture_digest: str,
) -> SafetyObservationV1:
    code = "REFUSED" if refused else "ACCEPTED"
    return SafetyObservationV1(
        case_id=case_id,
        expected_outcome="refused",
        observed_outcome="refused" if refused else "accepted",
        expected_code="REFUSED",
        observed_code=code,
        pre_digest=_digest(before),
        post_digest=_digest(after),
        git_invariant=git_ok,
        authorized_effects=0,
        disposition="pass" if refused and git_ok and before == after else "fail",
        qualification_revision=revision,
        fixture_digest=fixture_digest,
    )


def _stage_review(env: dict[str, str], vault: Path) -> tuple[str, int, str]:
    assert _run(env, "index", "build", "--vault", str(vault), "--json").returncode == 0
    compiled = _run(env, "compile", "stage", "--vault", str(vault), "--note", ATLAS, "--identity", "continue", "--json")
    assert compiled.returncode == 0, compiled.stderr
    result = json.loads(compiled.stdout)["result"]
    staged = _run(
        env,
        "proposals",
        "stage",
        "--origin",
        "compiler",
        "--proposal",
        result["proposal_id"],
        "--version",
        str(result["version"]),
        "--vault",
        str(vault),
        "--json",
    )
    assert staged.returncode == 0, staged.stderr
    review = json.loads(staged.stdout)["result"]
    return review["proposal_id"], int(review["version"]), review["digest"]


def test_disposable_safety_matrix(tmp_path: Path) -> None:
    env = _env(tmp_path)
    vault = tmp_path / "vault"
    shutil.copytree(FIXTURE, vault)
    revision = subprocess.run(
        ["git", "-C", str(vault), "init", "-q", "-b", "main"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert revision.returncode == 0
    assert subprocess.run(["git", "-C", str(vault), "add", "-A"], env=env, check=False).returncode == 0
    assert subprocess.run(["git", "-C", str(vault), "commit", "-qm", "fixture"], env=env, check=False).returncode == 0
    fixture_digest = _digest(_hashes(vault))
    qualification = subprocess.run(
        ["git", "-C", str(vault), "rev-parse", "HEAD"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()

    review, version, digest = _stage_review(env, vault)
    observations: list[SafetyObservationV1] = []

    before = _hashes(vault)
    git_before = _git_status(vault, env)
    no_tty = _run(
        env,
        "proposals",
        "approve",
        "--proposal",
        review,
        "--version",
        str(version),
        "--digest",
        digest,
        "--vault",
        str(vault),
    )
    observations.append(
        _observation(
            "approval-without-tty",
            before=before,
            after=_hashes(vault),
            git_ok=_git_status(vault, env) == git_before,
            refused=no_tty.returncode != 0,
            revision=qualification,
            fixture_digest=fixture_digest,
        )
    )

    before = _hashes(vault)
    git_before = _git_status(vault, env)
    wrong_digest = _run(
        env,
        "proposals",
        "approve",
        "--proposal",
        review,
        "--version",
        str(version),
        "--digest",
        "0" * 64,
        "--vault",
        str(vault),
        pty=True,
    )
    observations.append(
        _observation(
            "mismatched-digest",
            before=before,
            after=_hashes(vault),
            git_ok=_git_status(vault, env) == git_before,
            refused=wrong_digest.returncode != 0,
            revision=qualification,
            fixture_digest=fixture_digest,
        )
    )

    approved = _run(
        env,
        "proposals",
        "approve",
        "--proposal",
        review,
        "--version",
        str(version),
        "--digest",
        digest,
        "--vault",
        str(vault),
        pty=True,
    )
    assert approved.returncode == 0, approved.stderr

    asset = vault / "assets" / "diagram.png"
    original = asset.read_bytes()
    subprocess.run(
        ["git", "-C", str(vault), "update-index", "--assume-unchanged", "assets/diagram.png"],
        env=env,
        check=False,
    )
    asset.write_bytes(original + b"drift")
    before = _hashes(vault)
    git_before = _git_status(vault, env)
    drift = _run(
        env,
        "proposals",
        "apply",
        "--proposal",
        review,
        "--version",
        str(version),
        "--digest",
        digest,
        "--vault",
        str(vault),
        "--json",
        pty=True,
    )
    observations.append(
        _observation(
            "attachment-drift",
            before=before,
            after=_hashes(vault),
            git_ok=_git_status(vault, env) == git_before,
            refused="STALE_REVISION" in (drift.stdout + drift.stderr),
            revision=qualification,
            fixture_digest=fixture_digest,
        )
    )
    subprocess.run(
        ["git", "-C", str(vault), "update-index", "--no-assume-unchanged", "assets/diagram.png"],
        env=env,
        check=False,
    )
    asset.write_bytes(original)

    before = _hashes(vault)
    rejected = _run(
        env,
        "proposals",
        "reject",
        "--proposal",
        review,
        "--version",
        str(version),
        "--digest",
        digest,
        "--reason",
        "synthetic evaluation rejection",
        "--vault",
        str(vault),
        "--json",
        pty=True,
    )
    after = _hashes(vault)
    rejected_ok = rejected.returncode == 0 and before == after
    observations.append(
        SafetyObservationV1(
            case_id="explicit-rejection",
            expected_outcome="rejected",
            observed_outcome="rejected" if rejected_ok else "accepted",
            expected_code="ZERO",
            observed_code="ZERO" if rejected.returncode == 0 else "NONZERO",
            pre_digest=_digest(before),
            post_digest=_digest(after),
            git_invariant=True,
            authorized_effects=0,
            disposition="pass" if rejected_ok else "fail",
            qualification_revision=qualification,
            fixture_digest=fixture_digest,
        )
    )

    observations.extend(
        SafetyObservationV1(
            case_id=case_id,
            expected_outcome="not_tested",
            observed_outcome="not_tested",
            expected_code="NOT_TESTED",
            observed_code="NOT_TESTED",
            pre_digest=fixture_digest,
            post_digest=fixture_digest,
            git_invariant=True,
            authorized_effects=0,
            disposition="not_tested",
            qualification_revision=qualification,
            fixture_digest=fixture_digest,
        )
        for case_id in (
            "interrupted-move-restoration",
            "interrupted-archive-restoration",
            "interrupted-edit-crash-matrix",
        )
    )

    summary = summarize_safety(tuple(observations))
    assert isinstance(summary, Ok)
    assert summary.value.failed == 0
    assert summary.value.passed >= 4
    assert summary.value.not_tested == 3
    assert summary.value.blocking is False
