from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import release_evidence as evidence  # noqa: E402

SOURCE_SHA = "a" * 40
WHEEL_BYTES = b"wheel-bytes"
SDIST_BYTES = b"sdist-bytes"
ARCHIVE_BYTES = b"archive-bytes"


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _artifact_set(tmp_path: Path) -> dict[str, Path]:
    archive = _write(tmp_path / "source.tar", ARCHIVE_BYTES)
    wheel = _write(tmp_path / "knot_base-0.1.0-py3-none-any.whl", WHEEL_BYTES)
    sdist = _write(tmp_path / "knot_base-0.1.0.tar.gz", SDIST_BYTES)
    package = tmp_path / "site-packages" / "knot_base"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("VERSION = '0.1.0'\n", encoding="utf-8")
    (package / "cli.py").write_text("def main():\n    return 0\n", encoding="utf-8")
    spdx = _write(tmp_path / "dependencies.spdx.json", b'{"spdxVersion":"SPDX-2.3"}')
    manifest = _write(tmp_path / "manifest.json", b'{"corpus_id":"kb-eval-v1"}')
    return {"archive": archive, "wheel": wheel, "sdist": sdist, "package": package, "spdx": spdx, "manifest": manifest}


def _eval_files(
    tmp_path: Path, artifacts: dict[str, Path], *, outcome: str = "PASS", run_id: str = "run-001"
) -> tuple[Path, Path]:
    package_digest = evidence.installed_package_digest(artifacts["package"])
    report = {
        "schema_version": 1,
        "result": {
            "schema_version": 1,
            "run_id": run_id,
            "outcome": outcome,
            "network": "offline",
            "build": {"package_digest": package_digest},
            "checksums": {"report": "0" * 64, "traces": "0" * 64, "judgments": "0" * 64},
        },
    }
    report_path = _write(tmp_path / "eval-report.json", json.dumps(report).encode())
    evidence_payload = {
        "schema_version": 1,
        "source_sha": SOURCE_SHA,
        "wheel_sha256": hashlib.sha256(WHEEL_BYTES).hexdigest(),
        "package_digest": package_digest,
        "corpus_manifest_sha256": hashlib.sha256((artifacts["manifest"]).read_bytes()).hexdigest(),
        "run_id": run_id,
        "outcome": outcome,
    }
    evidence_path = _write(tmp_path / "eval-evidence.json", json.dumps(evidence_payload).encode())
    return evidence_path, report_path


def _gates(**overrides: str) -> list[evidence.Gate]:
    return [evidence.Gate(identifier, overrides.get(identifier, "PASS")) for identifier in evidence.REQUIRED_GATES]


def _build(
    tmp_path: Path,
    *,
    host_family: str = "arch",
    host_profile: str = "linux-x86_64-cpython312",
    gates: list[evidence.Gate] | None = None,
    run_id: str = "run-001",
) -> evidence.QualificationEnvelopeV1:
    artifacts = _artifact_set(tmp_path)
    eval_evidence, eval_report = _eval_files(tmp_path, artifacts, run_id=run_id)
    return evidence.build_envelope(
        source_sha=SOURCE_SHA,
        source_archive=artifacts["archive"],
        wheel=artifacts["wheel"],
        sdist=artifacts["sdist"],
        installed_package_root=artifacts["package"],
        dependency_spdx=artifacts["spdx"],
        corpus_manifest=artifacts["manifest"],
        eval_evidence=eval_evidence,
        eval_report=eval_report,
        host_profile=host_profile,
        host_family=host_family,
        isolation=("user", "net", "mount"),
        gates=gates or _gates(),
    )


def test_envelope_round_trip_and_required_gates(tmp_path: Path) -> None:
    envelope = _build(tmp_path)
    assert evidence.QualificationEnvelopeV1.from_payload(envelope.payload()) == envelope
    assert {gate.id for gate in envelope.gates} == set(evidence.REQUIRED_GATES)
    assert envelope.eval_outcome == "PASS"


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("source_sha", "", "source revision"),
        ("source_sha", "0" * 40, "source revision"),
        ("wheel_sha256", "0" * 64, "wheel"),
        ("package_digest", "1" * 64, "package digest"),
        ("corpus_manifest_sha256", "2" * 64, "corpus hash"),
        ("run_id", "different", "run id"),
        ("outcome", "FAIL", "outcome"),
    ],
)
def test_mismatched_or_absent_evidence_is_rejected(tmp_path: Path, field: str, value: str, message: str) -> None:
    artifacts = _artifact_set(tmp_path)
    eval_evidence, eval_report = _eval_files(tmp_path, artifacts)
    payload = json.loads(eval_evidence.read_text(encoding="utf-8"))
    payload[field] = value
    eval_evidence.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(evidence.EvidenceError, match=message):
        evidence.build_envelope(
            source_sha=SOURCE_SHA,
            source_archive=artifacts["archive"],
            wheel=artifacts["wheel"],
            sdist=artifacts["sdist"],
            installed_package_root=artifacts["package"],
            dependency_spdx=artifacts["spdx"],
            corpus_manifest=artifacts["manifest"],
            eval_evidence=eval_evidence,
            eval_report=eval_report,
            host_profile="linux-x86_64-cpython312",
            host_family="arch",
            isolation=("user", "net"),
            gates=_gates(),
        )


def test_write_is_host_addressed_and_no_clobber(tmp_path: Path) -> None:
    root = tmp_path / "evidence"
    envelope = _build(tmp_path / "a")
    first = evidence.write_envelope(envelope, root)
    assert first == root / SOURCE_SHA / envelope.host_profile / envelope.eval_run_id / "envelope.json"
    assert first.is_file()
    with pytest.raises(evidence.EvidenceError, match="existing qualification run"):
        evidence.write_envelope(envelope, root)

    other = _build(tmp_path / "b", host_family="debian", host_profile="debian-12-x86_64-cpython312")
    second = evidence.write_envelope(other, root)
    assert second != first
    assert second.is_file()


def test_write_refuses_overlap_with_protected_paths(tmp_path: Path) -> None:
    envelope = _build(tmp_path)
    root = tmp_path / "evidence"
    with pytest.raises(evidence.EvidenceError, match="overlaps"):
        evidence.write_envelope(envelope, root, forbid=[root / "nested"])


def test_readiness_requires_both_families_and_all_required_gates(tmp_path: Path) -> None:
    arch = _build(tmp_path / "arch", host_family="arch", host_profile="linux-x86_64-cpython312")
    debian = _build(tmp_path / "debian", host_family="debian", host_profile="debian-12-x86_64-cpython312")
    report = evidence.readiness([arch, debian])
    assert report["ready"] is True, report
    assert report["families"] == ["arch", "debian"]

    only_arch = evidence.readiness([arch])
    assert only_arch["ready"] is False
    assert any("debian" in reason for reason in only_arch["reasons"])

    failed = _build(
        tmp_path / "failed",
        host_family="debian",
        host_profile="debian-12-x86_64-cpython312",
        gates=_gates(**{"installed-cli": "FAIL"}),
    )
    report = evidence.readiness([arch, failed])
    assert report["ready"] is False
    assert any("debian" in reason for reason in report["reasons"])


def test_unknown_gate_never_qualifies(tmp_path: Path) -> None:
    arch = _build(tmp_path / "arch", host_family="arch", host_profile="linux-x86_64-cpython312")
    debian = _build(
        tmp_path / "debian",
        host_family="debian",
        host_profile="debian-12-x86_64-cpython312",
        gates=_gates(**{"demo-v1-08": "UNKNOWN"}),
    )
    assert evidence.readiness([arch, debian])["ready"] is False


def test_envelope_payload_carries_no_machine_paths_or_secrets(tmp_path: Path) -> None:
    envelope = _build(tmp_path)
    text = json.dumps(envelope.payload(), sort_keys=True)
    assert str(tmp_path) not in text
    assert "/home/" not in text
    assert "token" not in text.lower()
    assert "password" not in text.lower()


def test_same_family_repeated_runs_are_independently_addressable(tmp_path: Path) -> None:
    root = tmp_path / "evidence"
    first = _build(tmp_path / "a", host_family="debian", host_profile="debian-12-x86_64-cpython312", run_id="run-001")
    second = _build(tmp_path / "b", host_family="debian", host_profile="debian-12-x86_64-cpython312", run_id="run-002")
    first_path = evidence.write_envelope(first, root)
    second_path = evidence.write_envelope(second, root)
    assert first_path != second_path
    assert first_path.is_file() and second_path.is_file()
