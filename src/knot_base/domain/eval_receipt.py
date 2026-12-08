"""Versioned evaluation receipts and comparison contracts (standard library only)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import cast

from knot_base.domain.evaluation import canonical_json_bytes, sha256_hex

RECEIPT_SCHEMA_VERSION = 1
COMPARISON_SCHEMA_VERSION = 1
ARM_STATUSES = frozenset({"EVALUATED", "DEFERRED", "LICENSE-BLOCKED", "NOT TESTED", "ERROR"})


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be nonempty text")
    return value


def _hash(value: object, name: str) -> str:
    text = _text(value, name)
    if len(text) != 64 or any(character not in "0123456789abcdef" for character in text):
        raise ValueError(f"{name} must be a lowercase sha256 digest")
    return text


def _mapping(value: object, name: str) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise ValueError(f"{name} must be an object")
    return cast("dict[str, object]", value)


@dataclass(frozen=True, slots=True)
class BuildIdentityV1:
    kind: str
    version: str
    git_head: str
    package_digest: str
    dirty: bool

    def __post_init__(self) -> None:
        if self.kind not in {"source", "installed", "unknown"}:
            raise ValueError("unsupported build kind")
        _text(self.version, "build version")
        _text(self.git_head, "build git head")
        _hash(self.package_digest, "package digest")

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "version": self.version,
            "git_head": self.git_head,
            "package_digest": self.package_digest,
            "dirty": self.dirty,
        }


@dataclass(frozen=True, slots=True)
class ArmResultV1:
    arm_id: str
    status: str
    reason: str
    scores: dict[str, float | None] = field(default_factory=dict)
    cost: dict[str, float | None] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _text(self.arm_id, "arm id")
        if self.status not in ARM_STATUSES:
            raise ValueError("unsupported arm status")
        if self.status != "EVALUATED" and not self.reason:
            raise ValueError("unmeasured arms require a reason")

    def to_dict(self) -> dict[str, object]:
        return {
            "arm_id": self.arm_id,
            "status": self.status,
            "reason": self.reason,
            "scores": dict(sorted(self.scores.items())),
            "cost": dict(sorted(self.cost.items())),
        }


@dataclass(frozen=True, slots=True)
class RunReceiptV1:
    schema_version: int
    run_id: str
    corpus_id: str
    revision: str
    subset: str
    suite: str
    manifest_sha256: str
    public_sha256: str
    judgment_sha256: str
    build: BuildIdentityV1
    settings_digest: str
    hardware: dict[str, str]
    network: str
    arms: tuple[ArmResultV1, ...]
    outcome: str
    checksums: dict[str, str]

    def __post_init__(self) -> None:
        if self.schema_version != RECEIPT_SCHEMA_VERSION:
            raise ValueError("unsupported receipt schema")
        try:
            parsed = uuid.UUID(self.run_id)
        except ValueError as exc:
            raise ValueError("run_id must be a UUIDv4") from exc
        if parsed.version != 4 or str(parsed) != self.run_id:
            raise ValueError("run_id must be a canonical lowercase UUIDv4")
        for value in (self.corpus_id, self.revision, self.subset, self.suite):
            _text(value, "receipt field")
        _hash(self.manifest_sha256, "manifest hash")
        _hash(self.public_sha256, "public hash")
        _hash(self.judgment_sha256, "judgment hash")
        _hash(self.settings_digest, "settings digest")
        if self.network not in {"offline", "explicit"}:
            raise ValueError("unsupported network mode")
        if self.outcome not in {"PASS", "NO-GO", "ERROR"}:
            raise ValueError("unsupported receipt outcome")
        ids = [arm.arm_id for arm in self.arms]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate arm IDs")

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "corpus_id": self.corpus_id,
            "revision": self.revision,
            "subset": self.subset,
            "suite": self.suite,
            "manifest_sha256": self.manifest_sha256,
            "public_sha256": self.public_sha256,
            "judgment_sha256": self.judgment_sha256,
            "build": self.build.to_dict(),
            "settings_digest": self.settings_digest,
            "hardware": dict(sorted(self.hardware.items())),
            "network": self.network,
            "arms": [arm.to_dict() for arm in self.arms],
            "outcome": self.outcome,
            "checksums": dict(sorted(self.checksums.items())),
        }


def encode_receipt(receipt: RunReceiptV1) -> bytes:
    return canonical_json_bytes(receipt.to_dict()) + b"\n"


def _arm_from(value: object) -> ArmResultV1:
    mapping = _mapping(value, "arm")
    scores_raw = _mapping(mapping.get("scores", {}), "arm scores")
    cost_raw = _mapping(mapping.get("cost", {}), "arm cost")
    scores: dict[str, float | None] = {}
    for key, item in scores_raw.items():
        if item is not None and not isinstance(item, (int, float)):
            raise ValueError("arm score must be numeric or null")
        scores[key] = None if item is None else float(item)
    cost: dict[str, float | None] = {}
    for key, item in cost_raw.items():
        if item is not None and not isinstance(item, (int, float)):
            raise ValueError("arm cost must be numeric or null")
        cost[key] = None if item is None else float(item)
    return ArmResultV1(
        arm_id=_text(mapping.get("arm_id"), "arm id"),
        status=_text(mapping.get("status"), "arm status"),
        reason=str(mapping.get("reason", "")),
        scores=scores,
        cost=cost,
    )


def decode_receipt(payload: object) -> RunReceiptV1:
    mapping = _mapping(payload, "receipt")
    build = _mapping(mapping.get("build"), "build")
    hardware_raw = _mapping(mapping.get("hardware", {}), "hardware")
    checksums_raw = _mapping(mapping.get("checksums", {}), "checksums")
    arms = tuple(_arm_from(item) for item in cast("list[object]", mapping.get("arms", [])))
    return RunReceiptV1(
        schema_version=cast("int", mapping.get("schema_version")),
        run_id=_text(mapping.get("run_id"), "run_id"),
        corpus_id=_text(mapping.get("corpus_id"), "corpus_id"),
        revision=_text(mapping.get("revision"), "revision"),
        subset=_text(mapping.get("subset"), "subset"),
        suite=_text(mapping.get("suite"), "suite"),
        manifest_sha256=_hash(mapping.get("manifest_sha256"), "manifest hash"),
        public_sha256=_hash(mapping.get("public_sha256"), "public hash"),
        judgment_sha256=_hash(mapping.get("judgment_sha256"), "judgment hash"),
        build=BuildIdentityV1(
            kind=_text(build.get("kind"), "build kind"),
            version=_text(build.get("version"), "build version"),
            git_head=_text(build.get("git_head"), "build git head"),
            package_digest=_hash(build.get("package_digest"), "package digest"),
            dirty=bool(build.get("dirty", False)),
        ),
        settings_digest=_hash(mapping.get("settings_digest"), "settings digest"),
        hardware={key: str(value) for key, value in hardware_raw.items()},
        network=_text(mapping.get("network"), "network"),
        arms=arms,
        outcome=_text(mapping.get("outcome"), "outcome"),
        checksums={key: _hash(value, "checksum") for key, value in checksums_raw.items()},
    )


def compare_receipts(base: RunReceiptV1, candidate: RunReceiptV1) -> dict[str, object]:
    mismatches: list[str] = []
    cost_mismatches: list[str] = []
    if base.corpus_id != candidate.corpus_id:
        mismatches.append("corpus_id")
    if base.revision != candidate.revision:
        mismatches.append("corpus_revision")
    if base.subset != candidate.subset:
        mismatches.append("subset")
    if base.suite != candidate.suite:
        mismatches.append("suite")
    if base.public_sha256 != candidate.public_sha256:
        mismatches.append("public_digest")
    if base.judgment_sha256 != candidate.judgment_sha256:
        mismatches.append("judgment_digest")
    if base.settings_digest != candidate.settings_digest:
        mismatches.append("settings_digest")
    if base.network != candidate.network:
        mismatches.append("network")
    if base.build.kind != candidate.build.kind:
        cost_mismatches.append("build_kind")
    if base.hardware != candidate.hardware:
        cost_mismatches.append("hardware")
    base_arms = {arm.arm_id: arm for arm in base.arms}
    candidate_arms = {arm.arm_id: arm for arm in candidate.arms}
    if set(base_arms) != set(candidate_arms):
        mismatches.append("arm_set")
    deltas: dict[str, dict[str, float | None]] = {}
    if mismatches:
        return {
            "schema_version": COMPARISON_SCHEMA_VERSION,
            "comparable": False,
            "comparable_cost": False,
            "mismatches": mismatches,
            "cost_mismatches": cost_mismatches,
            "deltas": deltas,
            "base_run": base.run_id,
            "candidate_run": candidate.run_id,
        }
    for arm_id in sorted(set(base_arms) & set(candidate_arms)):
        left = base_arms[arm_id]
        right = candidate_arms[arm_id]
        if left.status != "EVALUATED" or right.status != "EVALUATED":
            continue
        deltas[arm_id] = {}
        for key in sorted(set(left.scores) | set(right.scores)):
            left_value = left.scores.get(key)
            right_value = right.scores.get(key)
            deltas[arm_id][key] = (
                right_value - left_value if left_value is not None and right_value is not None else None
            )
    return {
        "schema_version": COMPARISON_SCHEMA_VERSION,
        "comparable": not mismatches,
        "comparable_cost": not mismatches and not cost_mismatches,
        "mismatches": mismatches,
        "cost_mismatches": cost_mismatches,
        "deltas": deltas,
        "base_run": base.run_id,
        "candidate_run": candidate.run_id,
    }


def markdown_report(receipt: RunReceiptV1) -> str:
    lines = [
        f"# Knot Base evaluation {receipt.run_id}",
        "",
        f"- Corpus: `{receipt.corpus_id}` revision `{receipt.revision}` ({receipt.subset})",
        f"- Suite: `{receipt.suite}`",
        f"- Manifest: `{receipt.manifest_sha256}`",
        f"- Public digest: `{receipt.public_sha256}`",
        f"- Judgment digest: `{receipt.judgment_sha256}`",
        f"- Settings digest: `{receipt.settings_digest}`",
        "- Tokenizer/seed: `native-search-tokens-v1` / `0`",
        f"- Build: {receipt.build.kind} `{receipt.build.version}` package `{receipt.build.package_digest}`"
        f" git `{receipt.build.git_head}` dirty `{str(receipt.build.dirty).lower()}`",
        f"- Network: {receipt.network}",
        f"- Outcome: **{receipt.outcome}**",
        "",
        "## Reproduction",
        "",
        "```bash",
        f"kb eval run --corpus {receipt.corpus_id} --bundle ABSOLUTE_BUNDLE "
        f"--subset {receipt.subset} --suite {receipt.suite} --json",
        f"kb eval report {receipt.run_id} --format markdown",
        "```",
        "",
        "Hardware: " + ", ".join(f"{key}={value}" for key, value in sorted(receipt.hardware.items())),
        "",
        "| Arm | Status | Recall@5 | nDCG@10 | Coverage | Citation | Path P | Cost ms/correct |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for arm in receipt.arms:
        lines.append(
            "| {arm} | {status} | {recall} | {ndcg} | {coverage} | {citation} | {path} | {cost} |".format(
                arm=arm.arm_id,
                status=arm.status,
                recall=_format(arm.scores.get("recall_5")),
                ndcg=_format(arm.scores.get("ndcg_10")),
                coverage=_format(arm.scores.get("span_coverage")),
                citation=_format(arm.scores.get("citation_correctness")),
                path=_format(arm.scores.get("path_precision")),
                cost=_format(arm.cost.get("cost_ms_per_correct")),
            )
        )
    lines.append("")
    return "\n".join(lines)


def _format(value: float | None) -> str:
    return "null" if value is None else f"{value:.4f}"


def receipt_digest(receipt: RunReceiptV1) -> str:
    return sha256_hex(encode_receipt(receipt))


__all__ = [
    "ARM_STATUSES",
    "COMPARISON_SCHEMA_VERSION",
    "RECEIPT_SCHEMA_VERSION",
    "ArmResultV1",
    "BuildIdentityV1",
    "RunReceiptV1",
    "compare_receipts",
    "decode_receipt",
    "encode_receipt",
    "markdown_report",
    "receipt_digest",
]
