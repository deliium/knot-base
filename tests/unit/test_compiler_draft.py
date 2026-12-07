from __future__ import annotations

from pathlib import Path

from tests.compiler_support import EmptySearch, snapshot_for

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader
from knot_base.application.compiler_cache import CompilerCache
from knot_base.application.compiler_decisions import decide_topics
from knot_base.application.compiler_draft import load_compiler_draft, stage_compilation
from knot_base.application.compiler_lineage import validate_lineage
from knot_base.application.compiler_render import render_draft
from knot_base.application.compiler_retrieval import gather_grounded_topics
from knot_base.domain.compilation import CompilationLimits
from knot_base.domain.identity import CacheKey, NoteId
from knot_base.domain.results import Err, Ok


def _prepared(tmp_path: Path):  # type: ignore[no-untyped-def]
    snapshot = snapshot_for()
    grounded = gather_grounded_topics(snapshot, EmptySearch(snapshot.revision, "g"), CompilationLimits())
    assert isinstance(grounded, Ok)
    decisions = decide_topics(snapshot, grounded.value, limits=CompilationLimits())
    slots = sorted({item.target_slot for item in decisions if item.action == "CREATE" and item.target_slot})
    allocations = {
        slot: NoteId.parse(f"{index:08d}-0000-4000-8000-{index:012d}") for index, slot in enumerate(slots, start=1)
    }
    rendered = render_draft(snapshot, decisions, allocations)
    assert isinstance(rendered, Ok)
    coverage = validate_lineage(snapshot, rendered.value)
    assert isinstance(coverage, Ok)
    root = tmp_path / "data"
    store = DerivedStore(root)
    cache = CompilerCache(store, DerivedStoreReader(root))
    return (snapshot, rendered.value, coverage.value, cache, store)  # type: ignore[return-value]


def test_repeat_stage_keeps_the_same_version_and_evidence(tmp_path: Path) -> None:
    snapshot, rendered, coverage, cache, _store = _prepared(tmp_path)  # type: ignore[misc]
    first = stage_compilation(snapshot, rendered, coverage, cache)
    second = stage_compilation(snapshot, rendered, coverage, cache)
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert first.value.version == second.value.version
    assert first.value.change is not None
    assert first.value.change.evidence_mappings


def test_corrupt_blob_cannot_be_loaded_as_a_draft(tmp_path: Path) -> None:
    snapshot, rendered, coverage, cache, store = _prepared(tmp_path)  # type: ignore[misc]
    staged = stage_compilation(snapshot, rendered, coverage, cache)
    assert isinstance(staged, Ok)
    assert staged.value.version is not None
    assert staged.value.change is not None
    operation = next(item for item in staged.value.change.operations if getattr(item, "blob", None) is not None)
    blob = operation.blob  # type: ignore[union-attr]
    assert blob is not None
    store.write_bytes(CacheKey(f"compiler/blob/{blob.content_hash.value}"), b"corrupt")
    loaded = load_compiler_draft(cache, staged.value.version.proposal_id, staged.value.version.revision_number)
    assert isinstance(loaded, Err)


def test_blocked_coverage_publishes_no_change(tmp_path: Path) -> None:
    snapshot, rendered, coverage, cache, _store = _prepared(tmp_path)  # type: ignore[misc]
    blocked = type(coverage)(
        schema_version=coverage.schema_version,
        snapshot_key=coverage.snapshot_key,
        rows=coverage.rows,
        counters=coverage.counters,
        status="blocked",
        issues=coverage.issues,
        report_hash=coverage.report_hash,
    )
    outcome = stage_compilation(snapshot, rendered, blocked, cache)
    assert isinstance(outcome, Ok)
    assert outcome.value.status == "blocked"
    assert outcome.value.change is None
