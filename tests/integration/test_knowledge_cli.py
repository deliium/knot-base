from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from knot_base import cli
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.knowledge import (
    Decision,
    DecisionId,
    EvidenceDigest,
    EvidenceId,
    NoteEndpoint,
    Publication,
    Relation,
    RelationId,
    TemporalContext,
)
from knot_base.domain.knowledge_codec import encode_record, subject_digest
from knot_base.domain.provenance import Evidence, NoteAnchor
from knot_base.domain.results import Ok
from knot_base.domain.structure import DocumentTree
from knot_base.domain.tree_builder import build_document_tree

PARSER = ObsidianMarkdownParser()
FIXTURES = Path(__file__).parents[1] / "fixtures"
T0 = "2026-12-07T00:00:00Z"


def invoke(args: list[str], home: Path) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with (
        mock.patch.dict(os.environ, {"HOME": str(home)}, clear=True),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        try:
            code = cli.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, stdout.getvalue(), stderr.getvalue()


def snapshot(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def note_bytes(note_id: str, kind: str, title: str, body: str = "Body.") -> bytes:
    return (f"---\nid: {note_id}\nkb_schema: 2\ntype: {kind}\ntitle: {title}\n---\n\n# {title}\n\n{body}\n").encode()


def write_note(root: Path, name: str, raw: bytes) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)


def tree_for(raw: bytes, note_id: NoteId, path: str) -> DocumentTree:
    parsed = PARSER.parse_document(VaultRelativePath(path), raw)
    assert isinstance(parsed, Ok)
    built = build_document_tree(parsed.value, raw, note_id)
    assert built.tree is not None
    return built.tree


def write_record(root: Path, record: object) -> None:
    from knot_base.domain.knowledge_codec import record_type_of

    record_type = record_type_of(record)  # type: ignore[arg-type]
    directories = {
        "evidence": "evidence",
        "relation": "relations",
        "decision": "decisions",
    }
    identifier = record.id
    relative = f".knowledge/{directories[record_type]}/{identifier}.json"
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(encode_record(record), encoding="utf-8")  # type: ignore[arg-type]


def build_cli_vault(root: Path) -> tuple[NoteId, NoteId, NoteId]:
    a = NoteId.parse("20000000-0000-4000-8000-000000000001")
    b = NoteId.parse("20000000-0000-4000-8000-000000000002")
    c = NoteId.parse("20000000-0000-4000-8000-000000000003")
    raw_a = note_bytes(a.value, "overview", "Alpha", "Alpha body.")
    raw_b = note_bytes(b.value, "concept", "Beta", "Beta body.")
    raw_c = note_bytes(c.value, "reference", "Gamma", "Gamma body.")
    write_note(root, "Alpha.md", raw_a)
    write_note(root, "Beta.md", raw_b)
    write_note(root, "Gamma.md", raw_c)
    evidence: list[Evidence] = []
    for note_id, raw, name, evidence_id in (
        (a, raw_a, "Alpha.md", "30000000-0000-4000-8000-000000000001"),
        (b, raw_b, "Beta.md", "30000000-0000-4000-8000-000000000002"),
    ):
        tree = tree_for(raw, note_id, name)
        node = next((item for item in tree.nodes if item.node_type == "block"), tree.node(tree.root_id))
        item = Evidence(
            id=EvidenceId.parse(evidence_id),
            anchor=NoteAnchor(
                note_id=note_id,
                node_id=node.node_id,
                snapshot_hash=ContentHash.of_bytes(raw),
                span=node.span,
                tree_schema_version=tree.schema_version,
                parser_version=tree.parser_version,
                binding="current",
            ),
            excerpt_hash=ContentHash.of_bytes(raw[node.span.start_byte : node.span.end_byte]),
            attribution="Fixture",
            temporal=TemporalContext(observed_at=T0),
        )
        evidence.append(item)
        write_record(root, item)
    for index, (source, target, item) in enumerate(((a, b, evidence[0]), (b, c, evidence[1])), start=1):
        relation_id = RelationId.parse(f"40000000-0000-4000-8000-{index:012d}")
        decision_id = DecisionId.parse(f"50000000-0000-4000-8000-{index:012d}")
        relation = Relation(
            id=relation_id,
            source=NoteEndpoint("note", source),
            target=NoteEndpoint("note", target),
            kind="references",
            status="verified",
            epistemic_status="asserted",
            evidence_ids=(item.id,),
            temporal=TemporalContext(observed_at=T0),
            publication=Publication("accepted", decision_id),
        )
        write_record(root, relation)
        write_record(
            root,
            Decision(
                id=decision_id,
                subject_kind="relation",
                subject_id=relation_id,
                subject_digest=subject_digest("relation", relation),
                evidence_digests=(EvidenceDigest(item.id, subject_digest("evidence", item)),),
                endpoint_claim_digests=(),
                outcome="accepted",
                decided_at=T0,
                actor_label="owner",
                rationale="Synthetic review.",
            ),
        )
    return a, b, c


def stdin_with(text: str) -> SimpleNamespace:
    return SimpleNamespace(buffer=io.BytesIO(text.encode("utf-8")))


def test_legacy_lint_is_read_only_and_reports_migration_previews(tmp_path: Path) -> None:
    vault = FIXTURES / "vault"
    before = snapshot(vault)
    code, stdout, _stderr = invoke(["knowledge", "lint", "--vault", str(vault), "--json"], tmp_path)
    assert code == 0
    payload = json.loads(stdout)
    assert payload["ok"] is True
    assert payload["result"]["legacy"]
    assert {item["code"] for item in payload["result"]["diagnostics"]} >= {"legacy_record_needs_review"}
    assert snapshot(vault) == before


def test_blocking_lint_returns_exit_4(tmp_path: Path) -> None:
    vault = FIXTURES / "rich-vault"
    code, stdout, _stderr = invoke(["knowledge", "lint", "--vault", str(vault), "--json"], tmp_path)
    assert code == 4
    payload = json.loads(stdout)
    assert any(item["code"] == "duplicate_note_id" for item in payload["result"]["diagnostics"])


def test_export_and_check_import_round_trip(tmp_path: Path) -> None:
    vault = FIXTURES / "vault"
    code, exported, _stderr = invoke(["knowledge", "export", "--vault", str(vault), "--json"], tmp_path)
    assert code == 0
    envelope = json.loads(exported)
    assert envelope["schema_version"] == 1
    assert envelope["note_paths"]

    stdin = stdin_with(exported)
    stdout = io.StringIO()
    stderr = io.StringIO()
    with (
        mock.patch.dict(os.environ, {"HOME": str(tmp_path)}, clear=True),
        mock.patch("sys.stdin", stdin),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        code = cli.main(["knowledge", "check-import", "--vault", str(vault), "--json"])
    assert code == 0, stderr.getvalue()
    payload = json.loads(stdout.getvalue())
    assert payload["result"]["state"] == "validated"
    assert payload["result"]["graph_digest"]


def test_resolve_requires_origin_for_wikilinks(tmp_path: Path) -> None:
    vault = FIXTURES / "vault"
    code, _stdout, _stderr = invoke(["knowledge", "resolve", "[[Atlas]]", "--vault", str(vault), "--json"], tmp_path)
    assert code == 2
    code, stdout, _stderr = invoke(
        [
            "knowledge",
            "resolve",
            "[[Atlas]]",
            "--origin",
            "65f2f872-b9f1-4e31-81d1-51328562b089",
            "--vault",
            str(vault),
            "--json",
        ],
        tmp_path,
    )
    assert code == 0
    assert json.loads(stdout)["result"]["state"] in {"resolved", "not_found"}


def test_missing_provenance_and_path_exit_3(tmp_path: Path) -> None:
    vault = FIXTURES / "vault"
    code, _stdout, _stderr = invoke(
        [
            "knowledge",
            "provenance",
            "30000000-0000-4000-8000-000000000099",
            "--vault",
            str(vault),
            "--json",
        ],
        tmp_path,
    )
    assert code == 3


def test_two_hop_path_and_neighbors_from_cli(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    a, b, c = build_cli_vault(vault)
    before = snapshot(vault)
    code, stdout, stderr = invoke(["knowledge", "path", str(a), str(c), "--vault", str(vault), "--json"], tmp_path)
    assert code == 0, stderr
    result = json.loads(stdout)["result"]
    assert result["state"] == "found"
    assert result["temporal_filter"] == "unfiltered"
    assert [step["source"]["id"] for step in result["steps"]] == [a.value, b.value]
    assert [step["target"]["id"] for step in result["steps"]] == [b.value, c.value]

    code, stdout, _stderr = invoke(["knowledge", "neighbors", str(a), "--vault", str(vault), "--json"], tmp_path)
    assert code == 0
    neighbors = json.loads(stdout)["result"]
    items = neighbors["items"]
    assert neighbors["temporal_filter"] == "unfiltered"
    assert [item["endpoint"]["id"] for item in items] == [b.value]

    code, stdout, _stderr = invoke(["knowledge", "path", str(c), str(a), "--vault", str(vault), "--json"], tmp_path)
    assert code == 0
    assert json.loads(stdout)["result"]["state"] == "no_path"
    assert snapshot(vault) == before


def test_candidate_stdin_never_promotes(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    a, b, _c = build_cli_vault(vault)
    proposal = {
        "schema_version": 2,
        "record_type": "relation",
        "record": {
            "id": "40000000-0000-4000-8000-000000000099",
            "source": {"kind": "note", "id": a.value},
            "target": {"kind": "note", "id": b.value},
            "kind": "similar_to",
            "status": "inferred",
            "epistemic_status": "uncertain",
            "evidence_ids": ["30000000-0000-4000-8000-000000000001"],
            "temporal": {
                "observed_at": T0,
                "valid_from": None,
                "valid_until": None,
                "software": None,
                "version": None,
            },
            "publication": {"state": "unreviewed", "decision_id": None},
        },
    }
    stdin = stdin_with(json.dumps([proposal]))
    stdout = io.StringIO()
    stderr = io.StringIO()
    with (
        mock.patch.dict(os.environ, {"HOME": str(tmp_path)}, clear=True),
        mock.patch("sys.stdin", stdin),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        code = cli.main(["knowledge", "candidates", str(a), "--proposal-stdin", "--vault", str(vault), "--json"])
    assert code == 0
    result = json.loads(stdout.getvalue())["result"]
    assert [item["relation_id"] for item in result["items"]] == [proposal["record"]["id"]]
    assert all(item["status"] == "inferred" for item in result["items"])

    code, stdout, _stderr = invoke(["knowledge", "path", str(a), str(b), "--vault", str(vault), "--json"], tmp_path)
    assert code == 0
    found = json.loads(stdout)["result"]
    assert all(step["relation_id"] != proposal["record"]["id"] for step in found["steps"])


def test_export_rejects_an_oversized_envelope_before_writing(tmp_path: Path) -> None:
    vault = FIXTURES / "knowledge-vault"
    with mock.patch.object(cli, "MAX_INTERCHANGE_BYTES", 10):
        code, stdout, _stderr = invoke(["knowledge", "export", "--vault", str(vault)], tmp_path)
    assert code == 2
    assert "{" not in stdout


def test_verbose_knowledge_logging_is_structured_and_redacted(tmp_path: Path) -> None:
    vault = FIXTURES / "knowledge-vault"
    a = "20000000-0000-4000-8000-000000000001"
    c = "20000000-0000-4000-8000-000000000003"
    code, _stdout, stderr = invoke(["knowledge", "path", a, c, "--vault", str(vault), "--json", "--verbose"], tmp_path)
    assert code == 0
    assert "knowledge_snapshot_validated" in stderr
    assert "knowledge_graph_built" in stderr
    assert "knowledge_command_completed" in stderr
    assert "Measurement overview" not in stderr
    assert a not in stderr
    assert c not in stderr
