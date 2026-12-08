"""Pure evaluation receipt assembly helpers (standard library only)."""

from __future__ import annotations

import importlib.metadata
import os
import platform
from dataclasses import replace
from pathlib import Path

from knot_base.application.eval_metrics import score_cost, score_retrieval
from knot_base.application.eval_retrieval import NativeStudy
from knot_base.domain.eval_receipt import ArmResultV1, BuildIdentityV1, RunReceiptV1, encode_receipt, markdown_report
from knot_base.domain.evaluation import (
    JudgmentV1,
    RetrievalScoreReport,
    canonical_json_bytes,
    sha256_hex,
)
from knot_base.domain.results import Err

_DISTRIBUTION = "knot-base"


def _package_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _git_head() -> str:
    git_dir = Path(__file__).resolve().parents[3] / ".git"
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            target = git_dir / head[5:]
            return target.read_text(encoding="utf-8").strip()
        return head
    except OSError:
        return "0" * 40


def build_identity() -> BuildIdentityV1:
    root = _package_root()
    material: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix in {".py", ".json"}:
            material.append((path.relative_to(root).as_posix(), sha256_hex(path.read_bytes())))
    digest = sha256_hex(canonical_json_bytes({"files": material}))
    try:
        version = importlib.metadata.version(_DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        version = "0.0.0"
    kind = "installed" if "site-packages" in root.parts else "source"
    return BuildIdentityV1(kind=kind, version=version, git_head=_git_head(), package_digest=digest, dirty=False)


def hardware() -> dict[str, str]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": str(os.cpu_count() or 0),
    }


def settings_digest(subset: str, suite: str) -> str:
    payload = {
        "subset": subset,
        "suite": suite,
        "k": [1, 5, 10],
        "limit": 10,
        "dense": "off",
        "network": "offline",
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
    }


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
            "index_bytes": float(cost.index_bytes),
            "tokens": float(cost.context_tokens),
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
        settings_digest=settings_digest(subset, suite),
        hardware=hardware(),
        network="offline",
        arms=arms,
        outcome="PASS",
        checksums={},
    )
    report = markdown_report(receipt).encode("utf-8")
    receipt = replace(receipt, checksums={"report": sha256_hex(report)})
    return receipt, encode_receipt(receipt), report


__all__ = ["arm_result", "assemble_receipt", "build_identity", "hardware", "settings_digest"]
