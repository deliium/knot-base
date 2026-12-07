from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from knot_base import cli
from knot_base.adapters.derived_store import DerivedStore
from knot_base.adapters.knowledge_reader import KnowledgeReadSession
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.note_reader import VaultNoteReader
from knot_base.adapters.vault_scan import FileSystemVaultInventoryProvider
from knot_base.application.knowledge_queries import inspect_evidence
from knot_base.application.knowledge_snapshot import load_knowledge_snapshot
from knot_base.application.structure import StructureScanRequest, scan_structure
from knot_base.cli import _graph_digest
from knot_base.domain.identity import VaultFingerprint, VaultRelativePath
from knot_base.domain.knowledge import Claim, Decision, EvidenceId, RelationId, TemporalContext
from knot_base.domain.knowledge_codec import (
    RecordRefusal,
    decode_record,
    encode_record,
    subject_digest,
)
from knot_base.domain.results import Ok
from knot_base.domain.vault import InventoryRules
from knot_base.runtime.paths import identify_vault

FIXTURE = Path(__file__).parents[1] / "fixtures" / "knowledge-vault"
PARSER = ObsidianMarkdownParser()
CLAIM_ID = "10000000-0000-4000-8000-000000000001"
DECISION_ID = "50000000-0000-4000-8000-000000000003"


def copy_fixture(destination: Path) -> Path:
    shutil.copytree(FIXTURE, destination)
    return destination


def hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


def load(root: Path):
    with KnowledgeReadSession(root) as session:
        inventory = session.scan(InventoryRules())
        assert isinstance(inventory, Ok)
        result = load_knowledge_snapshot(inventory.value, session, PARSER, session=session, rules=InventoryRules())
        assert isinstance(result, Ok), result.error.code
        return result.value


def view(snapshot) -> tuple[object, ...]:
    return (
        tuple(sorted(note.id.value for note in snapshot.notes)),
        tuple(
            sorted(
                (
                    relation.id.value,
                    relation.kind,
                    snapshot.state_of("relation", relation.id.value),
                    relation.publication.state,
                )
                for relation in snapshot.relations
            )
        ),
        tuple(
            sorted(
                (trail.note_id.value, tuple(step.target_note_id.value for step in trail.steps))
                for trail in snapshot.trails
            )
        ),
        tuple(sorted((item.kind, item.identifier, item.state) for item in snapshot.classifications)),
        tuple(sorted((item.code, item.severity) for item in snapshot.diagnostics)),
    )


def structure_manifests(root: Path, cache: Path):
    store = DerivedStore(cache)
    inventory = FileSystemVaultInventoryProvider().scan(root, InventoryRules())
    assert isinstance(inventory, Ok)
    identity = identify_vault(root)
    assert isinstance(identity, Ok)
    result = scan_structure(
        StructureScanRequest(
            VaultFingerprint(identity.value.fingerprint.value),
            inventory.value,
            VaultNoteReader(root),
            ObsidianMarkdownParser(),
            store,
            store,
        )
    )
    assert isinstance(result, Ok)
    return tuple(
        sorted(
            (
                manifest.note_id.value,
                manifest.tree_digest,
                tuple((str(locator.node_id), locator.span.start_byte) for locator in manifest.node_locators),
            )
            for manifest in result.value.manifests
        )
    )


def run_git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def init_repo(root: Path) -> None:
    run_git("init", "-b", "main", cwd=root)
    run_git("config", "user.email", "fixture@example.invalid", cwd=root)
    run_git("config", "user.name", "Fixture", cwd=root)
    run_git("add", ".", cwd=root)
    run_git("commit", "-q", "-m", "fixture", cwd=root)


def run_cli(args: list[str], home: Path, stdin_text: str | None = None) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    stdin = SimpleNamespace(buffer=io.BytesIO((stdin_text or "").encode("utf-8")))
    with (
        mock.patch.dict(os.environ, {"HOME": str(home)}, clear=True),
        mock.patch("sys.stdin", stdin),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        try:
            code = cli.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, stdout.getvalue(), stderr.getvalue()


def rewrite_record(root: Path, record: object, relative: str) -> None:
    (root / relative).write_text(encode_record(record), encoding="utf-8")  # type: ignore[arg-type]


def test_clone_preserves_identity_relations_evidence_and_temporal_context(tmp_path: Path) -> None:
    origin = copy_fixture(tmp_path / "origin")
    init_repo(origin)
    clone = tmp_path / "clone"
    run_git("clone", "--local", "--no-hardlinks", str(origin), str(clone), cwd=tmp_path)
    original = load(origin)
    cloned = load(clone)
    assert view(original) == view(cloned)
    assert [note.id for note in original.notes] == [note.id for note in cloned.notes]
    assert [relation.id for relation in original.relations] == [relation.id for relation in cloned.relations]
    assert hashes(origin) == hashes(clone)


def test_structural_rebuild_matches_across_clones(tmp_path: Path) -> None:
    origin = copy_fixture(tmp_path / "origin")
    init_repo(origin)
    clone = tmp_path / "clone"
    run_git("clone", "--local", "--no-hardlinks", str(origin), str(clone), cwd=tmp_path)
    first = structure_manifests(origin, tmp_path / "cache-a")
    second = structure_manifests(clone, tmp_path / "cache-b")
    assert first == second


def test_export_reimport_and_companion_only_copy_parity(tmp_path: Path) -> None:
    origin = copy_fixture(tmp_path / "origin")
    code, exported, stderr = run_cli(["knowledge", "export", "--vault", str(origin)], tmp_path / "home")
    assert code == 0, stderr
    envelope = json.loads(exported)

    companion = copy_fixture(tmp_path / "companion")
    for directory in ("claims", "relations", "decisions", "evidence", "transformations", "sources"):
        shutil.rmtree(companion / ".knowledge" / directory)
    (companion / ".knowledge" / "policy.json").unlink()
    before = hashes(companion)
    code, stdout, stderr = run_cli(
        ["knowledge", "check-import", "--vault", str(companion), "--json"],
        tmp_path / "home",
        exported,
    )
    assert code == 0, stderr + stdout
    payload = json.loads(stdout)
    assert payload["result"]["state"] == "validated"
    assert payload["result"]["graph_digest"] == _graph_digest(load(origin))
    assert hashes(companion) == before
    assert envelope["note_paths"]


def test_git_conflict_markers_are_refused_and_clean_merge_invalidates_old_binding(tmp_path: Path) -> None:
    root = copy_fixture(tmp_path / "vault")
    claim_path = root / ".knowledge/claims" / f"{CLAIM_ID}.json"
    base = claim_path.read_text(encoding="utf-8")
    ours = base.replace("At 20 C the reading is 10 units.", "At 20 C the reading is 10.5 units.")
    theirs = base.replace("At 20 C the reading is 10 units.", "At 20 C the reading is 9.5 units.")
    base_file = tmp_path / "base.json"
    ours_file = tmp_path / "ours.json"
    theirs_file = tmp_path / "theirs.json"
    base_file.write_text(base)
    ours_file.write_text(ours)
    theirs_file.write_text(theirs)
    merged = subprocess.run(
        ["git", "merge-file", "-p", str(ours_file), str(base_file), str(theirs_file)],
        capture_output=True,
        text=True,
    )
    conflicted = merged.stdout.encode()
    decoded = decode_record(VaultRelativePath(f".knowledge/claims/{CLAIM_ID}.json"), conflicted)
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "knowledge_conflict"

    # A clean merged edit under the same claim UUID with a fresh decision keeps the new
    # claim accepted, but old relations that bound the previous claim digest are quarantined.
    original = load(root)
    claim = original.claim(original.claims[0].id)
    assert isinstance(claim, Claim)
    changed = Claim(
        id=claim.id,
        note_id=claim.note_id,
        statement="At 20 C the reading is 10.5 units.",
        origin=claim.origin,
        epistemic_status=claim.epistemic_status,
        evidence_ids=claim.evidence_ids,
        temporal=claim.temporal,
        publication=claim.publication,
    )
    decision = original.decision(claim.publication.decision_id)
    assert isinstance(decision, Decision)
    evidence = next(item for item in original.evidence if item.id in claim.evidence_ids)
    from knot_base.domain.knowledge import EvidenceDigest

    renewed = Decision(
        id=decision.id,
        subject_kind="claim",
        subject_id=changed.id,
        subject_digest=subject_digest("claim", changed),
        evidence_digests=(EvidenceDigest(evidence.id, subject_digest("evidence", evidence)),),
        endpoint_claim_digests=(),
        outcome="accepted",
        decided_at=decision.decided_at,
        actor_label=decision.actor_label,
        rationale="Re-reviewed changed claim.",
    )
    rewrite_record(root, changed, f".knowledge/claims/{CLAIM_ID}.json")
    rewrite_record(root, renewed, f".knowledge/decisions/{DECISION_ID}.json")
    after = load(root)
    assert after.state_of("claim", CLAIM_ID) == "confirmed"
    bound = [relation for relation in after.relations if relation.kind in {"contradicts", "supersedes"}]
    assert bound
    assert all(after.state_of("relation", relation.id.value) != "confirmed" for relation in bound)


def test_rename_preserves_identity_and_cited_asset_removal_is_reported(tmp_path: Path) -> None:
    root = copy_fixture(tmp_path / "vault")
    original = load(root)
    (root / "Concept.md").rename(root / "Moved-Concept.md")
    renamed = load(root)
    assert {note.id for note in renamed.notes} == {note.id for note in original.notes}
    assert [relation.id for relation in renamed.confirmed_relations()] == [
        relation.id for relation in original.confirmed_relations()
    ]
    assert all(renamed.state_of("evidence", item.id.value) == "confirmed" for item in original.evidence)

    (root / "assets/specimen.png").unlink()
    removed = load(root)
    assert any(item.code == "missing_attachment" for item in removed.diagnostics)


def test_duplicate_uuid_and_v1_preview_preserve_originals(tmp_path: Path) -> None:
    root = copy_fixture(tmp_path / "vault")
    duplicate = (root / "Concept.md").read_text(encoding="utf-8")
    (root / "Concept-copy.md").write_text(duplicate, encoding="utf-8")
    snapshot = load(root)
    assert any(item.code == "duplicate_note_id" and item.severity == "blocking" for item in snapshot.diagnostics)

    legacy = Path(__file__).parents[1] / "fixtures" / "vault"
    code, stdout, _stderr = run_cli(["knowledge", "lint", "--vault", str(legacy), "--json"], tmp_path / "home")
    assert code == 0
    assert any(item["record_type"] == "relation" for item in json.loads(stdout)["result"]["legacy"])


def test_provenance_excerpt_is_explicit_and_historical_archive_is_labelled(tmp_path: Path) -> None:
    root = copy_fixture(tmp_path / "vault")
    snapshot = load(root)
    source_evidence = next(item for item in snapshot.evidence if item.id.value.endswith("0003"))
    with KnowledgeReadSession(root) as session:
        inspected = inspect_evidence(snapshot, source_evidence.id, include_excerpt=True, reader=session, parser=PARSER)
    assert inspected.excerpt is not None
    assert inspected.excerpt.state == "ok"
    assert inspected.excerpt.text is not None
    assert inspected.excerpt.text.startswith("Specimen")


def test_provenance_reports_cited_attachment_status(tmp_path: Path) -> None:
    root = copy_fixture(tmp_path / "vault")
    evidence_id = EvidenceId.parse("30000000-0000-4000-8000-000000000003")
    evidence_path = root / ".knowledge/evidence" / f"{evidence_id.value}.json"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    evidence["record"]["attachments"] = ["assets/specimen.png"]
    evidence_path.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    snapshot = load(root)
    item = snapshot.evidence_item(evidence_id)
    assert item is not None
    with KnowledgeReadSession(root) as session:
        inspected = inspect_evidence(snapshot, evidence_id, include_excerpt=True, reader=session, parser=PARSER)
    assert inspected.state == "current"
    assert inspected.attachments_missing == ()
    assert inspected.excerpt is not None and inspected.excerpt.text == "Specimen"

    (root / "assets/specimen.png").unlink()
    snapshot = load(root)
    with KnowledgeReadSession(root) as session:
        missing = inspect_evidence(snapshot, evidence_id, include_excerpt=True, reader=session, parser=PARSER)
    assert missing.state == "missing"
    assert missing.attachments_missing == (VaultRelativePath("assets/specimen.png"),)
    assert missing.excerpt is None


def test_graph_digest_includes_temporal_context(tmp_path: Path) -> None:
    root = copy_fixture(tmp_path / "vault")
    original = load(root)
    relation_id = RelationId.parse("40000000-0000-4000-8000-000000000005")
    relation = original.relation(relation_id)
    assert relation is not None
    changed = replace(relation, temporal=TemporalContext(observed_at="2030-01-02T03:04:05Z"))
    rewrite_record(root, changed, f".knowledge/relations/{relation_id.value}.json")
    after = load(root)
    assert _graph_digest(original) != _graph_digest(after)


def test_knowledge_fixture_manifest_matches() -> None:
    manifest_path = Path(__file__).parents[1] / "fixtures" / "knowledge-vault-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
    actual = hashes(FIXTURE)
    assert actual == {path: record["sha256"] for path, record in manifest.items()}
    for path, record in manifest.items():
        assert (FIXTURE / path).stat().st_size == record["size"]
