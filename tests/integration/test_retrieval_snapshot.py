from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path

from tests.retrieval_support import FIXTURES, hashes, knowledge_view, write_note

from knot_base.adapters.knowledge_reader import KnowledgeReadSession
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.application.knowledge_snapshot import load_knowledge_snapshot
from knot_base.application.retrieval_snapshot import build_retrieval_snapshot
from knot_base.domain.identity import NoteId
from knot_base.domain.markdown import LineIndex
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


def test_incomplete_projection_is_reported_as_partial() -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    partial = replace(view.knowledge, trees=())
    result = build_retrieval_snapshot(partial)
    assert isinstance(result, Ok), result
    assert result.value.coverage.partial
    assert result.value.coverage.omitted_notes
    assert "missing_note_projection" in result.value.coverage.reasons


def test_bytes_edited_between_scans_advance_the_generation(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    shutil.copytree(FIXTURES / "knowledge-vault", vault)
    before = knowledge_view(vault)
    overview = vault / "Overview.md"
    overview.write_bytes(overview.read_bytes() + b"\nA later sentence.\n")
    after = knowledge_view(vault)
    assert after.revision != before.revision
    assert after.generation != before.generation


def test_replaced_cited_asset_advances_the_generation(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    shutil.copytree(FIXTURES / "knowledge-vault", vault)
    before = knowledge_view(vault)
    asset = vault / "assets" / "specimen.png"
    asset.write_bytes(asset.read_bytes() + b"replaced")
    after = knowledge_view(vault)
    assert after.revision != before.revision
    assert after.generation != before.generation


def test_co_occurring_evidence_without_a_mapping_is_not_projected(tmp_path: Path) -> None:
    from knot_base.domain.knowledge import EvidenceId

    vault = tmp_path / "vault"
    shutil.copytree(FIXTURES / "knowledge-vault", vault)
    (vault / ".knowledge" / "transformations" / "60000000-0000-4000-8000-000000000001.json").unlink()
    view = knowledge_view(vault)
    assert view.exact_copies == ()
    assert all(unit.origin != "source_original" for unit in view.units)
    note_check = view.check(EvidenceId.parse("30000000-0000-4000-8000-000000000001"))
    source_check = view.check(EvidenceId.parse("30000000-0000-4000-8000-000000000003"))
    assert note_check is not None and note_check.state == "current"
    assert source_check is not None and source_check.state == "current"


def _write_exact_copy_fixture(vault: Path) -> str:
    """Add a note whose anchor byte-equals the checked-in source excerpt."""

    note_id = "20000000-0000-4000-8000-000000000006"
    evidence_id = "30000000-0000-4000-8000-000000000004"
    write_note(vault, "Copy.md", note_id, "Specimen", title="Copy note")
    first = knowledge_view(vault)
    note = NoteId.parse(note_id)
    raw = first.raw(note)
    tree = first.tree(note)
    owner = first.note(note)
    assert raw is not None and tree is not None and owner is not None
    start = raw.index(b"Specimen")
    end = start + len(b"Specimen")
    node = next(node for node in tree.nodes if node.span.start_byte <= start and end <= node.span.end_byte)
    span = LineIndex(raw).span(start, end)
    evidence = {
        "schema_version": 2,
        "record_type": "evidence",
        "record": {
            "id": evidence_id,
            "anchor": {
                "kind": "note",
                "note_id": note_id,
                "node_id": str(node.node_id),
                "snapshot_hash": owner.snapshot_hash.value,
                "span": {
                    "start_byte": span.start_byte,
                    "end_byte": span.end_byte,
                    "start_line": span.start_line,
                    "end_line": span.end_line,
                    "start_column": span.start_column,
                    "end_column": span.end_column,
                },
                "tree_schema_version": tree.schema_version,
                "parser_version": tree.parser_version,
                "binding": "current",
            },
            "excerpt_hash": hashlib.sha256(b"Specimen").hexdigest(),
            "attribution": "Fixture owner",
            "temporal": {
                "observed_at": "2026-12-07T00:00:00Z",
                "software": None,
                "valid_from": None,
                "valid_until": None,
                "version": None,
            },
            "attachments": [],
            "confidence": None,
        },
    }
    (vault / ".knowledge" / "evidence" / f"{evidence_id}.json").write_text(
        json.dumps(evidence, sort_keys=True), encoding="utf-8"
    )
    transformation = {
        "schema_version": 2,
        "record_type": "transformation",
        "record": {
            "id": "60000000-0000-4000-8000-000000000002",
            "inputs": ["30000000-0000-4000-8000-000000000003"],
            "outputs": [evidence_id],
            "operation": "copy",
            "decision_id": None,
        },
    }
    (vault / ".knowledge" / "transformations" / "60000000-0000-4000-8000-000000000002.json").write_text(
        json.dumps(transformation, sort_keys=True), encoding="utf-8"
    )
    return evidence_id


def test_exact_copy_mapping_projects_both_coordinates(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    shutil.copytree(FIXTURES / "knowledge-vault", vault)
    evidence_id = _write_exact_copy_fixture(vault)
    view = knowledge_view(vault)
    assert len(view.exact_copies) == 1
    pair = view.exact_copies[0]
    assert pair.note_evidence_id.value == evidence_id
    assert pair.source_evidence_id.value == "30000000-0000-4000-8000-000000000003"
    assert pair.decision_bound is False
    originals = [unit for unit in view.units if unit.origin == "source_original"]
    assert len(originals) == 1
    original = originals[0]
    assert original.source_locator is not None
    assert (original.source_locator.start_byte, original.source_locator.end_byte) == (0, 8)
    assert view.source_raw(original.source_locator.source_id)[:8] == b"Specimen"
