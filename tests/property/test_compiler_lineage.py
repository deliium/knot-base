from __future__ import annotations

import dataclasses

from hypothesis import given
from hypothesis import strategies as st
from tests.compiler_support import EmptySearch, snapshot_for

from knot_base.application.compiler_decisions import decide_topics
from knot_base.application.compiler_lineage import _check_footnotes, validate_lineage
from knot_base.application.compiler_render import render_draft
from knot_base.application.compiler_retrieval import gather_grounded_topics
from knot_base.domain.compilation import (
    CompilationLimits,
    OutputNote,
    RenderDraft,
    SnapshotKey,
)
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.results import Ok


def _render():  # type: ignore[no-untyped-def]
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
    return snapshot, rendered.value


def _draft(raw: bytes) -> RenderDraft:
    note = OutputNote(
        note_id=NoteId.parse("eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"),
        path=VaultRelativePath("draft.md"),
        role="concept",
        raw=raw,
        created=True,
        source_note_id=None,
    )
    return RenderDraft(
        snapshot_key=SnapshotKey(ContentHash.of_bytes(b"snapshot")),
        outputs=(note,),
        assets=(),
        link_migrations=(),
    )


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-", min_size=1, max_size=24))
def test_orphan_footnote_reference_is_always_detected(footnote: str) -> None:
    issues = _check_footnotes(_draft(f"Body[^{footnote}]".encode()))
    assert any(issue.code == "COMPILER_FOOTNOTE_UNRESOLVED" for issue in issues)
    defined = _check_footnotes(_draft(f"Body[^{footnote}]\n\n[^{footnote}]: note".encode()))
    assert not any(issue.code == "COMPILER_FOOTNOTE_UNRESOLVED" for issue in defined)


def test_mutating_a_protected_cell_removes_exact_credit() -> None:
    snapshot, draft = _render()
    target = next(note for note in draft.outputs if b"| Alpha  | 0 ops/s" in note.raw)
    mutated_raw = target.raw.replace(b"0.50 ms", b"0.51 ms", 1)
    assert mutated_raw != target.raw
    mutated = dataclasses.replace(
        draft,
        outputs=tuple(
            dataclasses.replace(note, raw=mutated_raw) if note.note_id == target.note_id else note
            for note in draft.outputs
        ),
    )
    report = validate_lineage(snapshot, mutated)
    assert isinstance(report, Ok)
    assert report.value.counters.unresolved > 0
    assert report.value.status == "blocked"


def test_unmodified_render_keeps_one_exact_destination_per_copied_element() -> None:
    snapshot, draft = _render()
    report = validate_lineage(snapshot, draft)
    assert isinstance(report, Ok)
    assert report.value.counters.unresolved == 0
    assert report.value.counters.verified_bytes > 0
