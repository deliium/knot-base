from __future__ import annotations

import shutil
from pathlib import Path

from tests.retrieval_support import FIXTURES, hashes, knowledge_view

from knot_base.adapters.knowledge_reader import KnowledgeReadSession
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.application.knowledge_snapshot import load_knowledge_snapshot
from knot_base.application.retrieval_snapshot import build_retrieval_snapshot
from knot_base.domain.identity import NoteId
from knot_base.domain.results import Ok
from knot_base.domain.vault import InventoryRules

NOTE = NoteId.parse("20000000-0000-4000-8000-000000000001")


def test_fixture_view_is_coherent_and_mismatched_copy_is_not_projected() -> None:
    vault = FIXTURES / "knowledge-vault"
    before = hashes(vault)
    view = knowledge_view(vault)
    assert view.coverage.complete
    assert view.coverage.notes == 5
    assert view.units
    assert view.exact_copies == ()
    assert all(unit.source_locator is None for unit in view.units)
    assert note_path(view, NOTE) == "Overview.md"
    assert hashes(vault) == before


def note_path(view: object, note_id: NoteId) -> str:
    from knot_base.application.retrieval_snapshot import RetrievalSnapshot

    assert isinstance(view, RetrievalSnapshot)
    meta = view.meta(note_id)
    assert meta is not None
    return meta.path.value


def test_rename_with_same_uuid_and_bytes_keeps_evidence(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    shutil.copytree(FIXTURES / "knowledge-vault", vault)
    original = vault / "Overview.md"
    raw = original.read_bytes()
    (vault / "Renamed.md").write_bytes(raw)
    original.unlink()
    view = knowledge_view(vault)
    meta = view.meta(NOTE)
    assert meta is not None
    assert meta.path.value == "Renamed.md"
    assert view.coverage.complete


def test_retrieval_view_requires_the_opt_in_projection(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    shutil.copytree(FIXTURES / "knowledge-vault", vault)
    session = KnowledgeReadSession(vault)
    assert isinstance(session.open(), Ok)
    try:
        scanned = session.scan(InventoryRules())
        assert isinstance(scanned, Ok)
        plain = load_knowledge_snapshot(scanned.value, session, ObsidianMarkdownParser(), session=session)
        assert isinstance(plain, Ok)
        view = build_retrieval_snapshot(plain.value)
        assert not isinstance(view, Ok)
    finally:
        session.close()
