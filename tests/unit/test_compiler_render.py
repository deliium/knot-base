from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path

from tests.compiler_support import ATLAS_ID, COMPILER_VAULT, EmptySearch, snapshot_for, view_for

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader
from knot_base.application.compiler_cache import CompilerCache
from knot_base.application.compiler_decisions import decide_topics
from knot_base.application.compiler_draft import draft_note, load_compiler_draft, stage_compilation
from knot_base.application.compiler_lineage import validate_lineage
from knot_base.application.compiler_render import render_draft
from knot_base.application.compiler_retrieval import gather_grounded_topics
from knot_base.domain.compilation import CompilationLimits, ExistingArticle
from knot_base.domain.identity import NoteId
from knot_base.domain.results import Ok


def _decisions(snapshot: object):  # type: ignore[no-untyped-def]
    grounded = gather_grounded_topics(snapshot, EmptySearch(snapshot.revision, "g"), CompilationLimits())
    assert isinstance(grounded, Ok)
    return decide_topics(snapshot, grounded.value, limits=CompilationLimits())


def _allocations(decisions: object) -> dict[str, NoteId]:  # type: ignore[no-untyped-def]
    slots = sorted({item.target_slot for item in decisions if item.action == "CREATE" and item.target_slot})
    return {slot: NoteId.parse(f"{index:08d}-0000-4000-8000-{index:012d}") for index, slot in enumerate(slots, start=1)}


def test_rich_render_preserves_tables_and_protected_bytes() -> None:
    snapshot = snapshot_for()
    decisions = _decisions(snapshot)
    allocations = _allocations(decisions)
    rendered = render_draft(snapshot, decisions, allocations)
    assert isinstance(rendered, Ok), rendered
    draft = rendered.value
    assert not draft.blocked
    created = [note for note in draft.outputs if note.created and note.role != "overview"]
    assert created
    joined = b"\n".join(note.raw for note in created)
    for table in (
        b"| Alpha  | 0 ops/s    | 0.50 ms | baseline |",
        b"| Beta   | 1,024.75 ops/s | 12.25 ms | RU-EN mixed |",
        b"| small   | 0.00     | 0.125 |",
        b"$r = \\alpha / \\beta$",
        b"```mermaid",
        b"def ratio(alpha: float, beta: float) -> float:",
        b"![[assets/diagram.png|Measurement diagram]]",
    ):
        assert table in joined or any(table in note.raw for note in draft.outputs)
    coverage = validate_lineage(snapshot, draft)
    assert isinstance(coverage, Ok), coverage
    report = coverage.value
    assert report.status in {"verified_bytes", "needs_review"}
    assert report.counters.unresolved == 0
    assert report.counters.relocated >= 1
    assert report.counters.verified_bytes > 0
    assert report.report_hash is not None


def test_render_is_deterministic_for_identical_decisions() -> None:
    snapshot = snapshot_for()
    decisions = _decisions(snapshot)
    allocations = _allocations(decisions)
    first = render_draft(snapshot, decisions, allocations)
    second = render_draft(snapshot, decisions, allocations)
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert [note.raw for note in first.value.outputs] == [note.raw for note in second.value.outputs]


def test_stage_and_load_round_trip_is_version_stable(tmp_path: Path) -> None:
    snapshot = snapshot_for()
    decisions = _decisions(snapshot)
    allocations = _allocations(decisions)
    render = render_draft(snapshot, decisions, allocations)
    assert isinstance(render, Ok)
    coverage = validate_lineage(snapshot, render.value)
    assert isinstance(coverage, Ok)
    store = DerivedStore(tmp_path / "data")
    cache = CompilerCache(store, DerivedStoreReader(tmp_path / "data"))
    first = stage_compilation(snapshot, render.value, coverage.value, cache)
    assert isinstance(first, Ok), first
    outcome = first.value
    assert outcome.status == "draft"
    assert outcome.version is not None
    repeat = stage_compilation(snapshot, render.value, coverage.value, cache)
    assert isinstance(repeat, Ok)
    assert repeat.value.version == outcome.version
    loaded = load_compiler_draft(cache, outcome.version.proposal_id, outcome.version.revision_number)
    assert isinstance(loaded, Ok), loaded
    assert loaded.value.report.report_hash == coverage.value.report_hash
    mappings = loaded.value.envelope.change.evidence_mappings
    assert mappings
    assert {mapping.disposition for mapping in mappings} <= {"preserved", "relocated"}
    created = [
        operation for operation in loaded.value.envelope.change.operations if getattr(operation, "note_id", None)
    ]
    assert created
    note_id = created[0].note_id
    assert note_id is not None
    note = draft_note(cache, loaded.value, note_id)
    assert isinstance(note, Ok), note
    path, role, content = note.value
    assert path.value.endswith(".md")
    assert role == "note"
    assert content


def test_archive_records_each_inbound_reference(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    shutil.copytree(COMPILER_VAULT, vault)
    (vault / "inbound.md").write_text(
        '---\nid: cccccccc-cccc-4ccc-8ccc-cccccccccccc\ntitle: "Inbound"\n---\n\n'
        "See [[atlas.md|the atlas]] and ignore `[[atlas.md]]` in prose.\n",
        encoding="utf-8",
    )
    view = view_for(vault)
    snapshot = dataclasses.replace(snapshot_for(vault), input=ExistingArticle(ATLAS_ID, "archive"))
    decisions = _decisions(snapshot)
    allocations = _allocations(decisions)
    allocations["overview"] = NoteId.parse("dddddddd-dddd-4ddd-8ddd-dddddddddddd")
    rendered = render_draft(snapshot, decisions, allocations, view=view)
    assert isinstance(rendered, Ok), rendered
    sites = {migration.inbound_site for migration in rendered.value.link_migrations}
    assert "note:cccccccc-cccc-4ccc-8ccc-cccccccccccc" in sites
    assert all(
        migration.status == "pending"
        for migration in rendered.value.link_migrations
        if migration.inbound_site.startswith("note:")
    )


def test_orphan_footnote_reference_blocks_coverage() -> None:
    snapshot = snapshot_for()
    decisions = _decisions(snapshot)
    allocations = _allocations(decisions)
    rendered = render_draft(snapshot, decisions, allocations)
    assert isinstance(rendered, Ok)
    mutated = list(rendered.value.outputs)
    mutated[0] = dataclasses.replace(mutated[0], raw=mutated[0].raw + b"\n[^orphan]\n")
    broken = dataclasses.replace(rendered.value, outputs=tuple(mutated))
    coverage = validate_lineage(snapshot, broken)
    assert isinstance(coverage, Ok)
    assert coverage.value.status == "blocked"
    assert any(issue.code == "COMPILER_FOOTNOTE_UNRESOLVED" for issue in coverage.value.issues)


def test_blocked_render_has_no_actionable_change(tmp_path: Path) -> None:
    snapshot = snapshot_for()
    decisions = _decisions(snapshot)
    allocations = _allocations(decisions)
    rendered = render_draft(snapshot, decisions, allocations)
    assert isinstance(rendered, Ok)

    blocked = dataclasses.replace(rendered.value, blocked=True)
    coverage = validate_lineage(snapshot, blocked)
    assert isinstance(coverage, Ok)
    assert coverage.value.status == "blocked"
    cache = CompilerCache(DerivedStore(tmp_path / "data"), DerivedStoreReader(tmp_path / "data"))
    outcome = stage_compilation(snapshot, blocked, coverage.value, cache)
    assert isinstance(outcome, Ok)
    assert outcome.value.status == "blocked"
    assert outcome.value.change is None
