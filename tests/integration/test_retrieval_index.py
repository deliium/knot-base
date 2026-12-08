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


def _copy_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    shutil.copytree(VAULT, vault)
    return vault


def _build(index: object, view: object, *, rebuild: bool = False) -> object:
    from knot_base.adapters.retrieval_fts import FtsRetrievalIndex
    from knot_base.application.retrieval_snapshot import RetrievalSnapshot

    assert isinstance(index, FtsRetrievalIndex)
    assert isinstance(view, RetrievalSnapshot)
    return index.build(
        revision=view.revision,
        generation=view.generation,
        units=view.units,
        coverage=view.coverage,
        tags_by_note={meta.note_id: meta.tags for meta in view.notes},
        rebuild=rebuild,
    )


def test_rename_keeps_uuid_and_updates_path_postings(tmp_path: Path) -> None:
    vault = _copy_vault(tmp_path)
    view = knowledge_view(vault)
    index = retrieval_index(tmp_path / "index", view)
    original = vault / "Overview.md"
    (vault / "Renamed.md").write_bytes(original.read_bytes())
    original.unlink()
    renamed = knowledge_view(vault)
    rebuilt = _build(index, renamed)
    assert isinstance(rebuilt, Ok), rebuilt
    result = queries(renamed, index).search(
        RetrievalRequest(query="Measurement overview", limit=5, at=renamed.revision),
        SearchOptions(query="Measurement overview", limit=5),
    )
    assert isinstance(result, Ok), result
    assert any(hit.citation.path.value == "Renamed.md" for hit in result.value.hits)


def test_deleted_note_is_removed_from_the_index(tmp_path: Path) -> None:
    vault = _copy_vault(tmp_path)
    view = knowledge_view(vault)
    index = retrieval_index(tmp_path / "index", view)
    (vault / "Concept.md").unlink()
    after = knowledge_view(vault)
    built = _build(index, after)
    assert isinstance(built, Ok), built
    assert built.value.removed >= 1
    result = index.search(after.generation, SearchOptions(query="measurement principle", limit=10))
    assert isinstance(result, Ok)
    assert all(hit.row.note_id.value != "20000000-0000-4000-8000-000000000002" for hit in result.value)


def test_asset_change_advances_the_generation(tmp_path: Path) -> None:
    vault = _copy_vault(tmp_path)
    view = knowledge_view(vault)
    asset = vault / "assets" / "specimen.png"
    asset.write_bytes(asset.read_bytes() + b"changed")
    after = knowledge_view(vault)
    assert after.revision != view.revision
    assert after.generation != view.generation


def test_search_does_not_recover_a_stale_journal(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    journal = index.index_path.with_name(index.index_path.name + "-journal")
    journal.write_bytes(b"stale")
    blocked = index.search(view.generation, SearchOptions(query="atlas"))
    assert isinstance(blocked, Err)
    assert blocked.error.code == "RECOVERY_REQUIRED"
    assert journal.exists()
    rebuilt = _build(index, view, rebuild=True)
    assert isinstance(rebuilt, Ok), rebuilt
    assert not journal.exists()
    recovered = index.search(view.generation, SearchOptions(query="atlas"))
    assert isinstance(recovered, Ok)


def test_build_waits_then_reports_busy_when_a_writer_holds_the_lock(tmp_path: Path) -> None:
    import fcntl
    import os

    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    descriptor = os.open(str(index.lock_path), os.O_RDWR)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        blocked = _build(index, view, rebuild=True)
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)
    assert isinstance(blocked, Err)
    assert blocked.error.code == "BUSY"


def test_rebuild_is_blocked_while_a_reader_holds_a_shared_lock(tmp_path: Path) -> None:
    import fcntl
    import os

    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    descriptor = os.open(str(index.lock_path), os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_SH)
        blocked = _build(index, view, rebuild=True)
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)
    assert isinstance(blocked, Err)
    assert blocked.error.code == "BUSY"


def test_fault_before_replace_keeps_the_previous_generation(tmp_path: Path, monkeypatch: object) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    original = Path.replace

    def fail_replace(self: Path, target: str | Path) -> Path:
        if str(target).endswith("index.sqlite3"):
            raise OSError("simulated fault")
        return original(self, target)

    monkeypatch.setattr(Path, "replace", fail_replace)  # type: ignore[attr-defined]
    failed = _build(index, view, rebuild=True)
    monkeypatch.setattr(Path, "replace", original)  # type: ignore[attr-defined]
    assert isinstance(failed, Err)
    assert failed.error.code == "IO_FAILURE"
    assert index.generation() == Ok(view.generation)
    assert isinstance(index.search(view.generation, SearchOptions(query="atlas")), Ok)


def test_sql_failure_mid_update_rolls_back(tmp_path: Path, monkeypatch: object) -> None:
    import sqlite3

    from knot_base.adapters import retrieval_fts

    vault = _copy_vault(tmp_path)
    view = knowledge_view(vault)
    index = retrieval_index(tmp_path / "index", view)
    overview = vault / "Overview.md"
    overview.write_bytes(overview.read_bytes() + b"\nExtra sentence.\n")
    after = knowledge_view(vault)

    def fail(*args: object, **kwargs: object) -> int:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(retrieval_fts, "_bind_unit", fail)  # type: ignore[attr-defined]
    failed = _build(index, after)
    monkeypatch.undo()  # type: ignore[attr-defined]
    assert isinstance(failed, Err)
    assert failed.error.code == "RECOVERY_REQUIRED"
    assert index.generation() == Ok(view.generation)
    recovered = _build(index, after)
    assert isinstance(recovered, Ok), recovered


def test_incremental_and_full_rebuild_return_the_same_citations(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)

    def citations() -> list[object]:
        result = index.search(view.generation, SearchOptions(query="Measurement overview", limit=10))
        assert isinstance(result, Ok)
        return [
            (hit.row.note_id, hit.row.span.start_byte, hit.row.span.end_byte, hit.feed, hit.rank)
            for hit in result.value
        ]

    before = citations()
    incremental = _build(index, view)
    assert isinstance(incremental, Ok), incremental
    assert incremental.value.rebuilt is False
    assert citations() == before
    rebuilt = _build(index, view, rebuild=True)
    assert isinstance(rebuilt, Ok), rebuilt
    assert rebuilt.value.rebuilt is True
    assert citations() == before


def test_unit_cap_preserves_the_previous_generation(tmp_path: Path, monkeypatch: object) -> None:
    from knot_base.adapters import retrieval_fts

    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    before = index.index_path.read_bytes()
    monkeypatch.setattr(retrieval_fts, "MAX_INDEX_UNITS", 1)  # type: ignore[attr-defined]
    built = index.build(
        revision=view.revision,
        generation=view.generation,
        units=view.units,
        coverage=view.coverage,
        tags_by_note={meta.note_id: meta.tags for meta in view.notes},
        rebuild=True,
    )
    assert isinstance(built, Err)
    assert built.error.code == "INVALID_ARGUMENT"
    assert index.index_path.read_bytes() == before
    assert index.generation() == Ok(view.generation)


def test_unsafe_sidecar_refuses_publication(tmp_path: Path) -> None:
    view = knowledge_view(VAULT)
    index = retrieval_index(tmp_path, view)
    sidecar = index.index_path.with_name(index.index_path.name + "-wal")
    before = index.index_path.read_bytes()
    sidecar.symlink_to(index.index_path)
    built = index.build(
        revision=view.revision,
        generation=view.generation,
        units=view.units,
        coverage=view.coverage,
        tags_by_note={meta.note_id: meta.tags for meta in view.notes},
        rebuild=True,
    )
    assert isinstance(built, Err)
    assert built.error.code in {"RECOVERY_REQUIRED", "UNSAFE_PATH"}
    assert index.index_path.read_bytes() == before
    assert sidecar.is_symlink()
    sidecar.unlink()
    assert index.generation() == Ok(view.generation)


def test_duplicate_uuid_is_refused_before_index_build(tmp_path: Path) -> None:
    from knot_base.adapters.knowledge_reader import KnowledgeReadSession
    from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
    from knot_base.application.knowledge_snapshot import load_knowledge_snapshot
    from knot_base.domain.vault import InventoryRules

    copied = tmp_path / "vault"
    shutil.copytree(VAULT, copied)
    (copied / "Duplicate.md").write_text(
        "---\nid: 20000000-0000-4000-8000-000000000001\nkb_schema: 2\n"
        "type: concept\ntitle: Duplicate\n---\n\n# Duplicate\n",
        encoding="utf-8",
    )
    session = KnowledgeReadSession(copied.resolve())
    opened = session.open()
    assert isinstance(opened, Ok)
    try:
        scanned = session.scan(InventoryRules())
        assert isinstance(scanned, Ok)
        snapshot = load_knowledge_snapshot(
            scanned.value, session, ObsidianMarkdownParser(), session=session, rules=InventoryRules()
        )
        assert isinstance(snapshot, Ok)
        duplicate = [item for item in snapshot.value.diagnostics if item.code == "duplicate_note_id"]
        assert duplicate and all(item.severity == "blocking" for item in duplicate)
    finally:
        session.close()
