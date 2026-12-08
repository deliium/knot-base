#!/usr/bin/env python3
"""Fail-closed v1-08 release evidence envelope.

The tool binds a completed installed run to the exact source archive, wheel,
installed package, dependency SPDX inventory, evaluation corpus and evaluation
receipt it consumed. It never invokes the network, never imports the candidate
package and never executes code from an artifact.

A single envelope is diagnostic. Release readiness requires every required gate
to be ``PASS`` for the same source revision on each required host family.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

SCHEMA_VERSION = 1
STATUSES = ("PASS", "FAIL", "UNKNOWN")
REQUIRED_GATES = (
    "source-revision",
    "artifact-closure",
    "wheel-identity",
    "installed-package",
    "tests",
    "lint",
    "type",
    "coverage",
    "installed-cli",
    "eval",
    "demo-v1-02",
    "demo-v1-03",
    "demo-v1-04",
    "demo-v1-05",
    "demo-v1-06",
    "demo-v1-07",
    "demo-v1-08",
    "spdx",
)
REQUIRED_HOST_FAMILIES = ("arch", "debian")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
GIT_SHA = re.compile(r"^[0-9a-f]{40,64}$")
TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
HOST_FAMILY = re.compile(r"^[a-z][a-z0-9-]{0,31}$")


class EvidenceError(ValueError):
    """An input cannot produce a trustworthy release envelope."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as error:
        raise EvidenceError(f"cannot read {path}") from error
    return digest.hexdigest()


def _require_hash(value: object, field: str, pattern: re.Pattern[str] = HEX64) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise EvidenceError(f"{field} must be a lowercase hexadecimal digest")
    if set(value) == {"0"}:
        raise EvidenceError(f"{field} must not be all zeroes")
    return value


def _require_token(value: object, field: str, pattern: re.Pattern[str] = TOKEN) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise EvidenceError(f"{field} contains unsafe characters")
    return value


def canonical_json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def installed_package_digest(package_root: Path) -> str:
    """Recompute the v1-07 installed package digest over RECORD-verified files."""

    if not package_root.is_dir() or package_root.is_symlink():
        raise EvidenceError("installed package root must be a real directory")
    material: list[tuple[str, str]] = []
    for path in sorted(package_root.rglob("*")):
        if not path.is_file() or path.is_symlink() or "__pycache__" in path.parts:
            continue
        material.append((path.relative_to(package_root).as_posix(), sha256_file(path)))
    if not material:
        raise EvidenceError("installed package root is empty")
    payload = canonical_json({"files": material})
    return hashlib.sha256(payload).hexdigest()


def verify_record_hashes(package_root: Path) -> None:
    """Verify installed RECORD hashes for the package tree when a RECORD exists."""

    candidates = sorted(package_root.parent.glob("*.dist-info/RECORD"))
    if not candidates:
        return
    record = candidates[0]
    for line in record.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.rsplit(",", 2)
        if len(parts) != 3:
            raise EvidenceError("malformed installed RECORD")
        relative, encoded, _size = parts
        if not encoded.startswith("sha256="):
            continue
        target = package_root.parent / relative
        if not target.is_file():
            raise EvidenceError(f"RECORD references a missing file: {relative}")
        digest = base64.urlsafe_b64encode(hashlib.sha256(target.read_bytes()).digest()).rstrip(b"=").decode()
        if digest != encoded.removeprefix("sha256="):
            raise EvidenceError(f"installed RECORD hash mismatch: {relative}")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise EvidenceError(f"cannot read JSON from {path}") from error


def load_eval_evidence(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise EvidenceError("evaluation evidence must be schema 1")
    required = {
        "schema_version",
        "source_sha",
        "wheel_sha256",
        "package_digest",
        "corpus_manifest_sha256",
        "run_id",
        "outcome",
    }
    if set(payload) != required:
        raise EvidenceError("evaluation evidence has unknown or missing fields")
    _require_hash(payload["wheel_sha256"], "eval wheel")
    _require_hash(payload["package_digest"], "eval package digest")
    _require_hash(payload["corpus_manifest_sha256"], "eval corpus manifest")
    _require_token(payload["run_id"], "eval run id")
    if payload["source_sha"] != "":
        _require_hash(payload["source_sha"], "eval source revision", GIT_SHA)
    if not isinstance(payload["outcome"], str) or not payload["outcome"]:
        raise EvidenceError("eval outcome is required")
    return payload


def load_eval_receipt(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not isinstance(payload, dict) or "result" not in payload:
        raise EvidenceError("evaluation report must contain a result object")
    result = payload["result"]
    if not isinstance(result, dict) or result.get("schema_version") != 1:
        raise EvidenceError("evaluation receipt must be schema 1")
    build = result.get("build")
    if not isinstance(build, dict):
        raise EvidenceError("evaluation receipt is missing build identity")
    for field in ("package_digest", "wheel_sha256"):
        if field in build:
            _require_hash(build[field], f"receipt {field}")
    if not isinstance(result.get("run_id"), str):
        raise EvidenceError("evaluation receipt is missing run_id")
    if not isinstance(result.get("outcome"), str):
        raise EvidenceError("evaluation receipt is missing outcome")
    checksums = result.get("checksums")
    if not isinstance(checksums, dict):
        raise EvidenceError("evaluation receipt is missing checksums")
    return result


@dataclass(frozen=True, slots=True)
class Gate:
    id: str
    status: Literal["PASS", "FAIL", "UNKNOWN"]
    command: str = ""
    reason: str = ""

    def __post_init__(self) -> None:
        _require_token(self.id, "gate id")
        if self.status not in STATUSES:
            raise EvidenceError("gate status must be PASS, FAIL or UNKNOWN")
        if not isinstance(self.command, str) or not isinstance(self.reason, str):
            raise EvidenceError("gate command and reason must be text")

    def payload(self) -> dict[str, str]:
        return {"id": self.id, "status": self.status, "command": self.command, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class QualificationEnvelopeV1:
    source_sha: str
    source_archive_sha256: str
    wheel_sha256: str
    sdist_sha256: str | None
    installed_package_digest: str
    dependency_spdx_sha256: str | None
    corpus_manifest_sha256: str
    eval_run_id: str
    eval_evidence_sha256: str
    eval_receipt_sha256: str
    eval_report_sha256: str
    eval_outcome: str
    host_profile: str
    host_family: str
    isolation: tuple[str, ...]
    gates: tuple[Gate, ...]
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _require_hash(self.source_sha, "source revision", GIT_SHA)
        for value, field in (
            (self.source_archive_sha256, "source archive"),
            (self.wheel_sha256, "wheel"),
            (self.installed_package_digest, "installed package"),
            (self.corpus_manifest_sha256, "corpus manifest"),
            (self.eval_evidence_sha256, "evaluation evidence"),
            (self.eval_receipt_sha256, "evaluation receipt"),
            (self.eval_report_sha256, "evaluation report"),
        ):
            _require_hash(value, field)
        if self.sdist_sha256 is not None:
            _require_hash(self.sdist_sha256, "sdist")
        if self.dependency_spdx_sha256 is not None:
            _require_hash(self.dependency_spdx_sha256, "dependency SPDX")
        _require_token(self.eval_run_id, "evaluation run id")
        _require_token(self.host_profile, "host profile")
        _require_token(self.host_family, "host family", HOST_FAMILY)
        if not isinstance(self.eval_outcome, str) or not self.eval_outcome:
            raise EvidenceError("evaluation outcome is required")
        if not isinstance(self.isolation, tuple) or not self.isolation:
            raise EvidenceError("isolation flags are required")
        for flag in self.isolation:
            _require_token(flag, "isolation flag")
        if not isinstance(self.gates, tuple) or not self.gates:
            raise EvidenceError("gate evidence is required")
        identifiers = [gate.id for gate in self.gates]
        if len(set(identifiers)) != len(identifiers):
            raise EvidenceError("gate identifiers must be unique")
        if self.schema_version != SCHEMA_VERSION:
            raise EvidenceError("unsupported envelope schema")

    def gate_map(self) -> dict[str, Gate]:
        return {gate.id: gate for gate in self.gates}

    def payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "source_sha": self.source_sha,
            "source_archive_sha256": self.source_archive_sha256,
            "wheel_sha256": self.wheel_sha256,
            "sdist_sha256": self.sdist_sha256,
            "installed_package_digest": self.installed_package_digest,
            "dependency_spdx_sha256": self.dependency_spdx_sha256,
            "corpus_manifest_sha256": self.corpus_manifest_sha256,
            "eval_run_id": self.eval_run_id,
            "eval_evidence_sha256": self.eval_evidence_sha256,
            "eval_receipt_sha256": self.eval_receipt_sha256,
            "eval_report_sha256": self.eval_report_sha256,
            "eval_outcome": self.eval_outcome,
            "host_profile": self.host_profile,
            "host_family": self.host_family,
            "isolation": list(self.isolation),
            "gates": [gate.payload() for gate in self.gates],
        }

    @classmethod
    def from_payload(cls, payload: object) -> QualificationEnvelopeV1:
        if not isinstance(payload, dict):
            raise EvidenceError("envelope must be an object")
        expected = {
            "schema_version",
            "source_sha",
            "source_archive_sha256",
            "wheel_sha256",
            "sdist_sha256",
            "installed_package_digest",
            "dependency_spdx_sha256",
            "corpus_manifest_sha256",
            "eval_run_id",
            "eval_evidence_sha256",
            "eval_receipt_sha256",
            "eval_report_sha256",
            "eval_outcome",
            "host_profile",
            "host_family",
            "isolation",
            "gates",
        }
        if set(payload) != expected:
            raise EvidenceError("envelope has unknown or missing fields")
        gates = payload["gates"]
        if not isinstance(gates, list):
            raise EvidenceError("gate evidence must be a list")
        isolation = payload["isolation"]
        if not isinstance(isolation, list) or not all(isinstance(item, str) for item in isolation):
            raise EvidenceError("isolation flags must be a list of strings")
        return cls(
            schema_version=payload["schema_version"],
            source_sha=str(payload["source_sha"]),
            source_archive_sha256=str(payload["source_archive_sha256"]),
            wheel_sha256=str(payload["wheel_sha256"]),
            sdist_sha256=None if payload["sdist_sha256"] is None else str(payload["sdist_sha256"]),
            installed_package_digest=str(payload["installed_package_digest"]),
            dependency_spdx_sha256=(
                None if payload["dependency_spdx_sha256"] is None else str(payload["dependency_spdx_sha256"])
            ),
            corpus_manifest_sha256=str(payload["corpus_manifest_sha256"]),
            eval_run_id=str(payload["eval_run_id"]),
            eval_evidence_sha256=str(payload["eval_evidence_sha256"]),
            eval_receipt_sha256=str(payload["eval_receipt_sha256"]),
            eval_report_sha256=str(payload["eval_report_sha256"]),
            eval_outcome=str(payload["eval_outcome"]),
            host_profile=str(payload["host_profile"]),
            host_family=str(payload["host_family"]),
            isolation=tuple(str(item) for item in isolation),
            gates=tuple(
                Gate(
                    id=str(item["id"]),
                    status=str(item["status"]),  # type: ignore[arg-type]
                    command=str(item.get("command", "")),
                    reason=str(item.get("reason", "")),
                )
                for item in gates
                if isinstance(item, dict)
            ),
        )


def build_envelope(
    *,
    source_sha: str,
    source_archive: Path,
    wheel: Path,
    sdist: Path | None,
    installed_package_root: Path,
    dependency_spdx: Path | None,
    corpus_manifest: Path,
    eval_evidence: Path,
    eval_report: Path,
    host_profile: str,
    host_family: str,
    isolation: Iterable[str],
    gates: Iterable[Gate],
) -> QualificationEnvelopeV1:
    _require_hash(source_sha, "source revision", GIT_SHA)
    evidence = load_eval_evidence(eval_evidence)
    receipt = load_eval_receipt(eval_report)

    if evidence["source_sha"] != source_sha:
        raise EvidenceError("evaluation evidence is not bound to the selected source revision")
    verify_record_hashes(installed_package_root)
    package_digest = installed_package_digest(installed_package_root)
    if evidence["package_digest"] != package_digest:
        raise EvidenceError("evaluation evidence package digest does not match the installed package")
    if receipt["build"].get("package_digest") != package_digest:
        raise EvidenceError("evaluation receipt package digest does not match the installed package")
    wheel_sha = sha256_file(wheel)
    if evidence["wheel_sha256"] != wheel_sha:
        raise EvidenceError("evaluation evidence wheel hash does not match the selected wheel")
    if receipt["build"].get("wheel_sha256") not in (None, wheel_sha):
        raise EvidenceError("evaluation receipt wheel hash does not match the selected wheel")
    corpus_sha = sha256_file(corpus_manifest)
    if evidence["corpus_manifest_sha256"] != corpus_sha:
        raise EvidenceError("evaluation evidence corpus hash does not match the selected corpus")
    if evidence["run_id"] != receipt["run_id"]:
        raise EvidenceError("evaluation evidence run id does not match the receipt")
    if evidence["outcome"] != receipt["outcome"]:
        raise EvidenceError("evaluation evidence outcome does not match the receipt")
    if str(evidence["outcome"]).upper() != "PASS":
        raise EvidenceError("required evaluation outcome is not PASS")
    if receipt.get("network") not in (None, "offline"):
        raise EvidenceError("evaluation receipt was not produced offline")
    return QualificationEnvelopeV1(
        source_sha=source_sha,
        source_archive_sha256=sha256_file(source_archive),
        wheel_sha256=wheel_sha,
        sdist_sha256=None if sdist is None else sha256_file(sdist),
        installed_package_digest=package_digest,
        dependency_spdx_sha256=None if dependency_spdx is None else sha256_file(dependency_spdx),
        corpus_manifest_sha256=corpus_sha,
        eval_run_id=str(evidence["run_id"]),
        eval_evidence_sha256=sha256_file(eval_evidence),
        eval_receipt_sha256=hashlib.sha256(canonical_json(receipt)).hexdigest(),
        eval_report_sha256=sha256_file(eval_report),
        eval_outcome=str(evidence["outcome"]),
        host_profile=host_profile,
        host_family=host_family,
        isolation=tuple(sorted(set(isolation))),
        gates=tuple(sorted(gates, key=lambda gate: gate.id)),
    )


def _resolved(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except OSError as error:
        raise EvidenceError(f"cannot resolve {path}") from error


def _overlap(left: Path, right: Path) -> bool:
    return left == right or left.is_relative_to(right) or right.is_relative_to(left)


def write_envelope(
    envelope: QualificationEnvelopeV1,
    output_root: Path,
    *,
    forbid: Sequence[Path] = (),
) -> Path:
    root = _resolved(output_root)
    if not root.is_absolute():
        raise EvidenceError("evidence root must be absolute")
    target = root / envelope.source_sha / envelope.host_profile / envelope.eval_run_id
    for path in forbid:
        blocked = _resolved(path)
        if _overlap(root, blocked) or _overlap(target, blocked):
            raise EvidenceError("evidence root overlaps a protected input path")
    root.mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise EvidenceError("refusing to replace an existing qualification run")
    staging = Path(tempfile.mkdtemp(prefix=".envelope-", dir=target.parent))
    try:
        payload = canonical_json(envelope.payload()) + b"\n"
        descriptor = os.open(staging / "envelope.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
        try:
            os.write(descriptor, payload)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        try:
            staging.rename(target)
        except OSError as error:
            if target.exists():
                raise EvidenceError("refusing to replace an existing qualification run") from error
            raise
        _fsync_directory(target.parent)
        return target / "envelope.json"
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def load_envelope(path: Path) -> QualificationEnvelopeV1:
    return QualificationEnvelopeV1.from_payload(_read_json(path))


def load_envelopes(root: Path) -> tuple[QualificationEnvelopeV1, ...]:
    return tuple(
        load_envelope(path) for path in sorted(root.rglob("envelope.json")) if path.is_file() and not path.is_symlink()
    )


def readiness(envelopes: Sequence[QualificationEnvelopeV1]) -> dict[str, object]:
    required = set(REQUIRED_GATES)
    families: dict[str, list[QualificationEnvelopeV1]] = {}
    for envelope in envelopes:
        families.setdefault(envelope.host_family, []).append(envelope)
    reasons: list[str] = []
    for family in REQUIRED_HOST_FAMILIES:
        candidates = families.get(family, [])
        if not candidates:
            reasons.append(f"missing host family {family}")
            continue
        passing = [
            envelope
            for envelope in candidates
            if all(envelope.gate_map().get(gate_id, Gate(gate_id, "UNKNOWN")).status == "PASS" for gate_id in required)
        ]
        if not passing:
            reasons.append(f"no complete PASS envelope for host family {family}")
    revisions = {envelope.source_sha for envelope in envelopes}
    if len(revisions) > 1:
        reasons.append("evidence spans multiple source revisions")
    if not envelopes:
        reasons.append("no envelopes")
    return {
        "schema_version": SCHEMA_VERSION,
        "ready": not reasons,
        "reasons": reasons,
        "revisions": sorted(revisions),
        "families": sorted(families),
        "required_gates": list(REQUIRED_GATES),
        "required_host_families": list(REQUIRED_HOST_FAMILIES),
        "envelopes": len(envelopes),
    }


def _parse_gate(value: str) -> Gate:
    identifier, separator, remainder = value.partition("=")
    if not separator:
        raise argparse.ArgumentTypeError("gate must be ID=STATUS")
    status, _, reason = remainder.partition(":")
    return Gate(id=identifier, status=status, reason=reason)  # type: ignore[arg-type]


def _paths(values: Iterable[str] | None) -> tuple[Path, ...]:
    return tuple(Path(value) for value in values or ())


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Knot Base release evidence gate")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="validate inputs and publish one host envelope")
    create.add_argument("--source-sha", required=True)
    create.add_argument("--source-archive", type=Path, required=True)
    create.add_argument("--wheel", type=Path, required=True)
    create.add_argument("--sdist", type=Path)
    create.add_argument("--installed-package-root", type=Path, required=True)
    create.add_argument("--dependency-spdx", type=Path)
    create.add_argument("--corpus-manifest", type=Path, required=True)
    create.add_argument("--eval-evidence", type=Path, required=True)
    create.add_argument("--eval-report", type=Path, required=True)
    create.add_argument("--host-profile", required=True)
    create.add_argument("--host-family", required=True)
    create.add_argument("--isolation", action="append", default=[])
    create.add_argument("--gate", action="append", type=_parse_gate, default=[])
    create.add_argument("--output-root", type=Path, required=True)
    create.add_argument("--forbid", action="append", default=[])

    check = sub.add_parser("check", help="evaluate readiness across published envelopes")
    check.add_argument("--root", type=Path, required=True)
    check.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            envelope = build_envelope(
                source_sha=args.source_sha,
                source_archive=args.source_archive,
                wheel=args.wheel,
                sdist=args.sdist,
                installed_package_root=args.installed_package_root,
                dependency_spdx=args.dependency_spdx,
                corpus_manifest=args.corpus_manifest,
                eval_evidence=args.eval_evidence,
                eval_report=args.eval_report,
                host_profile=args.host_profile,
                host_family=args.host_family,
                isolation=args.isolation,
                gates=args.gate,
            )
            path = write_envelope(envelope, args.output_root, forbid=_paths(args.forbid))
            print(json.dumps({"schema_version": 1, "ok": True, "envelope": str(path)}, sort_keys=True))
            return 0
        report = readiness(load_envelopes(args.root))
        if args.json:
            print(json.dumps(report, sort_keys=True))
        else:
            print(f"ready: {report['ready']}")
            for reason in report["reasons"]:
                print(f"reason: {reason}")
        return 0 if report["ready"] else 1
    except (EvidenceError, OSError, KeyError, TypeError) as error:
        print(f"ERROR [RELEASE_EVIDENCE] {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
