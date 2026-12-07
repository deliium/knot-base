from __future__ import annotations

import shutil
from pathlib import Path

from tests.retrieval_support import FIXTURES, graph_for, hashes, knowledge_view, retrieval_index

from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.retrieval_queries import RetrievalQueries
from knot_base.domain.results import Err, Ok
from knot_base.domain.retrieval import RetrievalRequest
from knot_base.domain.retrieval_index import SearchOptions

VAULT = FIXTURES / "knowledge-vault"
NOTE = "20000000-0000-4000-8000-000000000001"


def queries(view: object, index: object) -> RetrievalQueries:
    from knot_base.adapters.retrieval_fts import FtsRetrievalIndex
    from knot_base.application.retrieval_snapshot import RetrievalSnapshot

    assert isinstance(view, RetrievalSnapshot)
    assert isinstance(index, FtsRetrievalIndex)
    return RetrievalQueries(view, index, graph=graph_for(view), context=BudgetedContextBuilder(view))


def test_build_then_search_is_grounded_and_offline(tmp_path: Path) -> None:
    before = hashes(VAULT)
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    response = queries(view, index).search(
        RetrievalRequest(query="Measurement overview", limit=5, at=view.revision),
        SearchOptions(query="Measurement overview", limit=5),
    )
    assert isinstance(response, Ok), response
    state = response.value
    assert state.effective_level == "L1_STRUCTURAL"
    assert state.hits
    for hit in state.hits:
        raw = view.raw(hit.candidate.note_id)
        assert raw is not None
        assert hit.citation.span.end_byte <= len(raw)
        assert hit.candidate.note_content_hash.value
    assert state.context is not None
    assert state.context.rendered
    assert hashes(VAULT) == before


def test_no_evidence_abstains_explicitly(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    response = queries(view, index).search(
        RetrievalRequest(query="zzzz-unlikely-token", limit=5, at=view.revision),
        SearchOptions(query="zzzz-unlikely-token", limit=5),
    )
    assert isinstance(response, Ok)
    state = response.value
    assert state.result.abstained
    assert "NO_EVIDENCE" in state.result.diagnostics
    assert state.hits == ()


def test_second_build_reuses_unchanged_notes(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    rebuilt = index.build(
        revision=view.revision,
        generation=view.generation,
        units=view.units,
        coverage=view.coverage,
        tags_by_note={meta.note_id: meta.tags for meta in view.notes},
    )
    assert isinstance(rebuilt, Ok)
    summary = rebuilt.value
    assert summary.added == 0
    assert summary.updated == 0
    assert summary.unchanged == len(view.notes)


def test_edited_note_invalidates_only_that_note(tmp_path: Path) -> None:
    copied = tmp_path / "vault"
    shutil.copytree(VAULT, copied)
    before = knowledge_view(copied)
    index = retrieval_index(tmp_path, before)
    note = copied / "Overview.md"
    note.write_bytes(note.read_bytes() + b"\nNew sentence for the index.\n")
    after = knowledge_view(copied)
    built = index.build(
        revision=after.revision,
        generation=after.generation,
        units=after.units,
        coverage=after.coverage,
        tags_by_note={meta.note_id: meta.tags for meta in after.notes},
    )
    assert isinstance(built, Ok)
    assert built.value.updated == 1
    assert built.value.unchanged == len(after.notes) - 1


def test_stale_generation_is_rejected(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    stale = index.search("0" * 64, SearchOptions(query="atlas"))
    assert isinstance(stale, Err)
    assert stale.error.code == "STALE_REVISION"


def test_corrupt_database_requires_rebuild_and_rebuild_recovers(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    index.index_path.write_bytes(b"not a database")
    broken = index.search(view.generation, SearchOptions(query="atlas"))
    assert isinstance(broken, Err)
    assert broken.error.code == "RECOVERY_REQUIRED"
    rebuilt = index.build(
        revision=view.revision,
        generation=view.generation,
        units=view.units,
        coverage=view.coverage,
        tags_by_note={meta.note_id: meta.tags for meta in view.notes},
        rebuild=True,
    )
    assert isinstance(rebuilt, Ok)
    assert rebuilt.value.rebuilt
    recovered = index.search(view.generation, SearchOptions(query="atlas"))
    assert isinstance(recovered, Ok)


def test_search_never_creates_missing_state(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    index.lock_path.unlink()
    result = index.search(view.generation, SearchOptions(query="atlas"))
    assert isinstance(result, Err)
    assert result.error.code == "NOT_FOUND"
    assert not index.lock_path.exists()


def test_filters_are_hard_constraints(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    filtered = index.search(view.generation, SearchOptions(query="atlas", tag="no-such-tag"))
    assert isinstance(filtered, Ok)
    assert filtered.value == ()
    overview = next(meta for meta in view.notes if meta.path.value == "Overview.md")
    by_note = index.search(view.generation, SearchOptions(query="atlas", note=overview.note_id))
    assert isinstance(by_note, Ok)
    assert by_note.value
    assert all(hit.row.note_id == overview.note_id for hit in by_note.value)
