from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "tests" / "fixtures" / "evaluation" / "v1"


def _env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir()
    env = dict(os.environ)
    env.update(
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "XDG_CACHE_HOME": str(tmp_path / "cache"),
            "XDG_DATA_HOME": str(tmp_path / "data"),
            "XDG_STATE_HOME": str(tmp_path / "state"),
        }
    )
    return env


def _run(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "knot_base.cli", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _hashes() -> dict[str, str]:
    return {
        path.relative_to(BUNDLE).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(BUNDLE.rglob("*"))
        if path.is_file()
    }


def test_offline_run_report_compare_and_immutable_bundle(tmp_path: Path) -> None:
    env = _env(tmp_path)
    before = _hashes()
    first = _run(env, "eval", "run", "--bundle", str(BUNDLE), "--subset", "smoke", "--json")
    assert first.returncode == 0, first.stderr
    first_payload = json.loads(first.stdout)
    assert first_payload["result"]["outcome"] == "PASS"
    first_id = first_payload["result"]["run_id"]

    second = _run(env, "eval", "run", "--bundle", str(BUNDLE), "--subset", "smoke", "--json")
    assert second.returncode == 0, second.stderr
    second_id = json.loads(second.stdout)["result"]["run_id"]
    assert first_id != second_id

    report = _run(env, "eval", "report", first_id, "--format", "markdown")
    assert report.returncode == 0, report.stderr
    assert "# Knot Base evaluation" in report.stdout
    assert "native-lexical" in report.stdout
    assert "NOT TESTED" in report.stdout

    report_json = _run(env, "eval", "report", first_id, "--format", "json")
    assert report_json.returncode == 0
    receipt = json.loads(report_json.stdout)["result"]
    assert receipt["outcome"] == "PASS"
    assert receipt["public_sha256"] == "8b1dcd9474e765ed793dee10306b2ed62cd74eb7c039f50db9f5c60de7ed5df9"
    assert "traces" in receipt["checksums"]
    assert "judgments" in receipt["checksums"]

    compared = _run(env, "eval", "compare", first_id, second_id, "--format", "json")
    assert compared.returncode == 0, compared.stderr
    payload = json.loads(compared.stdout)["result"]
    assert payload["comparable"] is True
    for arm in payload["deltas"].values():
        if "recall_5" in arm:
            assert arm["recall_5"] == 0.0
            assert arm["span_coverage"] == 0.0

    assert _hashes() == before


def test_malformed_and_missing_runs_fail_without_side_effects(tmp_path: Path) -> None:
    env = _env(tmp_path)
    malformed = _run(env, "eval", "report", "not-a-run-id")
    assert malformed.returncode != 0
    missing = _run(env, "eval", "report", "11111111-1111-4111-8111-111111111111")
    assert missing.returncode != 0
    invalid_bundle = _run(env, "eval", "run", "--bundle", "relative/path", "--json")
    assert invalid_bundle.returncode != 0


def test_compiler_suite_omits_retrieval_and_unqualified_profiles_fail(tmp_path: Path) -> None:
    env = _env(tmp_path)
    compiled = _run(env, "eval", "run", "--bundle", str(BUNDLE), "--subset", "smoke", "--suite", "compiler", "--json")
    assert compiled.returncode == 0, compiled.stderr
    run_id = json.loads(compiled.stdout)["result"]["run_id"]
    report = _run(env, "eval", "report", run_id, "--format", "json")
    assert report.returncode == 0, report.stderr
    receipt = json.loads(report.stdout)["result"]
    statuses = {arm["arm_id"]: arm["status"] for arm in receipt["arms"]}
    assert statuses["compiler-fidelity"] == "EVALUATED"
    assert statuses["review-safety"] == "EVALUATED"
    assert "native-lexical" not in statuses

    refused = _run(
        env,
        "eval",
        "run",
        "--bundle",
        str(BUNDLE),
        "--subset",
        "smoke",
        "--suite",
        "baseline",
        "--profile",
        "unqualified",
        "--json",
    )
    assert refused.returncode != 0
