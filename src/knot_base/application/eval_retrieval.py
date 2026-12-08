"""Pure retrieval-study contracts and arm registry.

Concrete wiring lives in the ``bootstrap`` composition root so the application layer
keeps its inward-only dependency direction.
"""

from __future__ import annotations

from dataclasses import dataclass

from knot_base.domain.evaluation import (
    A_F_ARM_IDS,
    NATIVE_ARM_IDS,
    ArmSpec,
    RetrievalTraceV1,
)
from knot_base.domain.results import Result, err, ok


@dataclass(frozen=True, slots=True)
class NativeStudy:
    arm: ArmSpec
    traces: tuple[RetrievalTraceV1, ...]
    generation: str
    revision: str
    index_builds: int
    elapsed_ms: int
    store_root: str = ""
    query_latency_ms: tuple[int, ...] = ()
    index_bytes: int = 0
    first_query_ms: int = 0
    index_elapsed_ms: int = 0
    peak_rss_bytes: int = 0
    repeat_mismatches: int = 0
    warm_latency_ms: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class NativePair:
    lexical: NativeStudy
    lexical_graph: NativeStudy


def available_arms() -> tuple[ArmSpec, ...]:
    native = tuple(
        ArmSpec(
            arm_id=arm_id,
            algorithm="native-retrieval",
            status="EVALUATED",
            graph=arm_id == "native-lexical-graph",
            level="L0_DIRECT" if arm_id == "native-l0" else "L1_STRUCTURAL",
            feeds=("identity", "lexical", "surface", "suffix")
            if arm_id in {"native-lexical", "native-lexical-graph"}
            else ("identity", "lexical", "surface", "structural", "suffix"),
        )
        for arm_id in NATIVE_ARM_IDS
    )
    unmeasured = tuple(
        ArmSpec(
            arm_id=arm_id,
            algorithm=f"hhkr-{arm_id}",
            status="NOT TESTED",
            reason="No qualified offline dense model, tokenizer or tree adapter is admitted in this build.",
        )
        for arm_id in A_F_ARM_IDS
    )
    return native + unmeasured


def validate_native_pair(lexical: NativeStudy, lexical_graph: NativeStudy) -> Result[None]:
    """Refuse to pair traces from different snapshots or a shared writable store."""

    if lexical.arm.arm_id != "native-lexical" or lexical_graph.arm.arm_id != "native-lexical-graph":
        return err("INVALID_ARGUMENT")
    if lexical.store_root == lexical_graph.store_root:
        return err("INVALID_ARGUMENT")
    if lexical.generation != lexical_graph.generation or lexical.revision != lexical_graph.revision:
        return err("STALE_REVISION")
    if {trace.query_id for trace in lexical.traces} != {trace.query_id for trace in lexical_graph.traces}:
        return err("INVALID_ARGUMENT")
    return ok(None)


__all__ = ["NativePair", "NativeStudy", "available_arms", "validate_native_pair"]
