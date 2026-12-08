"""Pure evaluation receipt assembly helpers (standard library only)."""

from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import subprocess
from dataclasses import replace
from pathlib import Path

from knot_base.application.eval_metrics import score_cost, score_retrieval
from knot_base.application.eval_retrieval import NativeStudy
from knot_base.domain.eval_receipt import ArmResultV1, BuildIdentityV1, RunReceiptV1, encode_receipt, markdown_report
from knot_base.domain.evaluation import (
    JudgmentV1,
    RetrievalScoreReport,
    canonical_json_bytes,
    judgment_from_dict,
    sha256_hex,
    trace_from_dict,
)
from knot_base.domain.results import Err, Result, err, ok

_DISTRIBUTION = "knot-base"


def _package_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _repository_root() -> Path | None:
    candidate = Path(__file__).resolve().parents[3]
    return candidate if (candidate / ".git").exists() else None


def _git_head() -> str:
    root = _repository_root()
    if root is None:
        return "0" * 40
    git_dir = root / ".git"
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            target = git_dir / head[5:]
            return target.read_text(encoding="utf-8").strip()
        return head
    except OSError:
        return "0" * 40


def _git_dirty() -> bool:
    root = _repository_root()
    if root is None:
        return False
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(result.stdout.strip())


def build_identity() -> BuildIdentityV1:
    root = _package_root()
    material: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            material.append((path.relative_to(root).as_posix(), sha256_hex(path.read_bytes())))
    digest = sha256_hex(canonical_json_bytes({"files": material}))
    try:
        version = importlib.metadata.version(_DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        version = "0.0.0"
    kind = "installed" if "site-packages" in root.parts else "source"
    return BuildIdentityV1(
        kind=kind,
        version=version,
        git_head="0" * 40 if kind == "installed" else _git_head(),
        package_digest=digest,
        dirty=False if kind == "installed" else _git_dirty(),
    )


def hardware() -> dict[str, str]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": str(os.cpu_count() or 0),
    }


def settings_digest(subset: str, suite: str, profile: str = "native-baseline") -> str:
    payload = {
        "subset": subset,
        "suite": suite,
        "profile": profile,
        "metrics_version": 1,
        "k": [1, 5, 10],
        "limit": 10,
        "dense": "off",
        "network": "offline",
        "tokenizer": "native-search-tokens-v1",
        "seed": 0,
        "budget": {"context_tokens": 1024, "context_bytes": 8192},
        "arms": ["native-lexical", "native-lexical-graph", "native-l0", "native-l1"],
    }
    return sha256_hex(canonical_json_bytes(payload))


def _arm_scores(report: RetrievalScoreReport) -> dict[str, float | None]:
    return {
        "recall_1": report.recall_1.value,
        "recall_5": report.recall_5.value,
        "recall_10": report.recall_10.value,
        "precision_1": report.precision_1.value,
        "precision_5": report.precision_5.value,
        "precision_10": report.precision_10.value,
        "mrr_10": report.mrr_10.value,
        "ndcg_5": report.ndcg_5.value,
        "ndcg_10": report.ndcg_10.value,
        "span_coverage": report.span_coverage.value,
        "span_redundancy": report.span_redundancy.value,
        "citation_correctness": report.citation_correctness.value,
        "answer_correctness": report.answer_correctness.value,
        "path_recall": report.path_recall.value,
        "path_precision": report.path_precision.value,
    }


def recompute_arm_scores(
    traces_bytes: bytes,
    judgments_bytes: bytes,
) -> Result[dict[str, dict[str, float | None]]]:
    """Recompute arm scores from the stored source-text-free projections."""

    try:
        traces_payload = json.loads(traces_bytes.decode("utf-8"))
        judgments_payload = json.loads(judgments_bytes.decode("utf-8"))
        judgments = tuple(judgment_from_dict(item) for item in judgments_payload.get("judgments", []))
        computed: dict[str, dict[str, float | None]] = {}
        for arm in traces_payload.get("arms", []):
            arm_id = arm.get("arm_id")
            if not isinstance(arm_id, str):
                return err("INVALID_ARGUMENT")
            traces = tuple(trace_from_dict(item) for item in arm.get("traces", []))
            report = score_retrieval(judgments, traces)
            if isinstance(report, Err):
                return report
            computed[arm_id] = _arm_scores(report.value)
        return ok(computed)
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, TypeError, ValueError):
        return err("INVALID_ARGUMENT")


def arm_result(study: NativeStudy, judgments: tuple[JudgmentV1, ...]) -> ArmResultV1:
    report = score_retrieval(judgments, study.traces)
    if isinstance(report, Err):
        return ArmResultV1(study.arm.arm_id, "ERROR", report.error.code)
    cost = score_cost(
        report.value,
        study.traces,
        elapsed_ms=study.elapsed_ms,
        query_latency_ms=study.query_latency_ms,
        index_bytes=study.index_bytes,
        first_query_ms=study.first_query_ms,
        index_elapsed_ms=study.index_elapsed_ms,
        peak_rss_bytes=study.peak_rss_bytes,
        repeat_mismatches=study.repeat_mismatches,
        warm_latency_ms=study.warm_latency_ms or None,
    )
    return ArmResultV1(
        arm_id=study.arm.arm_id,
        status="EVALUATED",
        reason="",
        scores=_arm_scores(report.value),
        cost={
            "elapsed_ms": float(cost.elapsed_ms),
            "p50_latency_ms": float(cost.p50_latency_ms),
            "p95_latency_ms": float(cost.p95_latency_ms),
            "first_query_ms": float(cost.first_query_ms),
            "index_elapsed_ms": float(cost.index_elapsed_ms),
            "index_bytes": float(cost.index_bytes),
            "peak_rss_bytes": float(cost.peak_rss_bytes),
            "tokens": float(cost.context_tokens),
            "repeat_mismatches": float(cost.repeat_mismatches),
            "cost_ms_per_correct": cost.cost_ms_per_correct.value,
            "tokens_per_correct": cost.tokens_per_correct.value,
        },
    )


def assemble_receipt(
    *,
    run_id: str,
    corpus_id: str,
    revision: str,
    subset: str,
    suite: str,
    manifest_sha256: str,
    public_sha256: str,
    judgment_sha256: str,
    arms: tuple[ArmResultV1, ...],
    checksums: dict[str, str] | None = None,
    outcome: str = "PASS",
    profile: str = "native-baseline",
) -> tuple[RunReceiptV1, bytes, bytes]:
    receipt = RunReceiptV1(
        schema_version=1,
        run_id=run_id,
        corpus_id=corpus_id,
        revision=revision,
        subset=subset,
        suite=suite,
        manifest_sha256=manifest_sha256,
        public_sha256=public_sha256,
        judgment_sha256=judgment_sha256,
        build=build_identity(),
        settings_digest=settings_digest(subset, suite, profile),
        hardware=hardware(),
        network="offline",
        arms=arms,
        outcome=outcome,
        checksums=dict(checksums or {}),
    )
    report = markdown_report(receipt).encode("utf-8")
    receipt = replace(receipt, checksums={**receipt.checksums, "report": sha256_hex(report)})
    return receipt, encode_receipt(receipt), report


__all__ = [
    "arm_result",
    "assemble_receipt",
    "build_identity",
    "hardware",
    "recompute_arm_scores",
    "settings_digest",
]
