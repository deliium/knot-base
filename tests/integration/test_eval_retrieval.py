from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from knot_base.application.eval_retrieval import available_arms, validate_native_pair
from knot_base.bootstrap import compose_eval_native_pair as run_native_pair
from knot_base.bootstrap import compose_eval_native_study as run_native_study
from knot_base.domain.evaluation import QueryV1
from knot_base.domain.results import Err, Ok
from knot_base.runtime.paths import XdgPaths

VAULT = Path(__file__).resolve().parents[1] / "fixtures" / "knowledge-vault"
QUERIES = (
    QueryV1("q1", "retrieval evidence", "en", "smoke", ("direct",), "f1"),
    QueryV1("q2", "graph relation path", "en", "smoke", ("multi-hop",), "f2"),
)


def _paths(tmp_path: Path, name: str) -> XdgPaths:
    root = tmp_path / name
    return XdgPaths(
        config=root / "config",
        cache=root / "cache",
        data=root / "data",
        state=root / "state",
        runtime=None,
    )


def test_native_pair_uses_independent_builds_and_matching_snapshot(tmp_path: Path) -> None:
    lexical = run_native_study(VAULT.resolve(), _paths(tmp_path, "lexical"), QUERIES, "native-lexical")
    graph = run_native_study(VAULT.resolve(), _paths(tmp_path, "graph"), QUERIES, "native-lexical-graph")
    assert isinstance(lexical, Ok) and isinstance(graph, Ok)

    checked = validate_native_pair(lexical.value, graph.value)
    assert isinstance(checked, Ok)
    assert lexical.value.generation == graph.value.generation
    assert lexical.value.revision == graph.value.revision
    assert lexical.value.store_root != graph.value.store_root
    assert lexical.value.index_builds == graph.value.index_builds == 1
    assert lexical.value.arm.graph is False
    assert graph.value.arm.graph is True
    assert {trace.query_id for trace in lexical.value.traces} == {"q1", "q2"}


def test_reusing_one_store_or_stale_generation_refuses_pairing(tmp_path: Path) -> None:
    shared = _paths(tmp_path, "shared")
    reused = run_native_pair(VAULT.resolve(), shared, shared, QUERIES)
    assert isinstance(reused, Err) and reused.error.code == "INVALID_ARGUMENT"

    lexical = run_native_study(VAULT.resolve(), _paths(tmp_path, "a"), QUERIES, "native-lexical")
    graph = run_native_study(VAULT.resolve(), _paths(tmp_path, "b"), QUERIES, "native-lexical-graph")
    assert isinstance(lexical, Ok) and isinstance(graph, Ok)
    stale = validate_native_pair(replace(lexical.value, generation="0" * 64), graph.value)
    assert isinstance(stale, Err) and stale.error.code == "STALE_REVISION"


def test_native_pair_helper_runs_both_arms(tmp_path: Path) -> None:
    pair = run_native_pair(VAULT.resolve(), _paths(tmp_path, "one"), _paths(tmp_path, "two"), QUERIES)
    assert isinstance(pair, Ok)
    assert pair.value.lexical.arm.arm_id == "native-lexical"
    assert pair.value.lexical_graph.arm.arm_id == "native-lexical-graph"


def test_l0_and_l1_are_separately_runnable(tmp_path: Path) -> None:
    l0 = run_native_study(VAULT.resolve(), _paths(tmp_path, "l0"), QUERIES, "native-l0")
    l1 = run_native_study(VAULT.resolve(), _paths(tmp_path, "l1"), QUERIES, "native-l1")
    assert isinstance(l0, Ok) and isinstance(l1, Ok)
    assert l0.value.arm.level == "L0_DIRECT"
    assert l1.value.arm.level == "L1_STRUCTURAL"
    assert l0.value.generation == l1.value.generation
    assert l0.value.store_root != l1.value.store_root


def test_unqualified_arms_are_visible_not_silently_substituted(tmp_path: Path) -> None:
    arms = available_arms()
    by_id = {arm.arm_id: arm for arm in arms}
    assert by_id["native-lexical"].status == "EVALUATED"
    for arm_id in ("A", "B", "C", "D", "E", "F"):
        assert by_id[arm_id].status == "NOT TESTED"
        assert by_id[arm_id].reason
    unsupported = run_native_study(VAULT.resolve(), _paths(tmp_path, "c"), QUERIES, "C")
    assert isinstance(unsupported, Err) and unsupported.error.code == "INVALID_ARGUMENT"
    assert not any(arm.level == "L2_REASONING" for arm in arms)


def test_empty_query_set_is_rejected(tmp_path: Path) -> None:
    result = run_native_study(VAULT.resolve(), _paths(tmp_path, "empty"), (), "native-lexical")
    assert isinstance(result, Err) and result.error.code == "INVALID_ARGUMENT"
