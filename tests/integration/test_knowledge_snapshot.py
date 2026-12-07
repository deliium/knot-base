from __future__ import annotations

import shutil
from pathlib import Path

from knot_base.adapters.knowledge_reader import KnowledgeReadSession, ReadBudget
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.application.knowledge_queries import inspect_evidence
from knot_base.application.knowledge_snapshot import RecordInput, load_knowledge_snapshot
from knot_base.domain.identity import ContentHash, NoteId, StructuralNodeId, VaultRelativePath
from knot_base.domain.knowledge import (
    Claim,
    ClaimDigest,
    ClaimEndpoint,
    ClaimId,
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
from knot_base.domain.knowledge_codec import (
    claim_binding_digest,
    encode_record,
    subject_digest,
)
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.provenance import (
    Evidence,
    NoteAnchor,
)
from knot_base.domain.results import Err, Ok
from knot_base.domain.structure import DocumentTree
from knot_base.domain.tree_builder import build_document_tree
from knot_base.domain.vault import InventoryRules

PARSER = ObsidianMarkdownParser()
T0 = "2026-12-07T00:00:00Z"


def note_bytes(note_id: str, kind: str, title: str, body: str = "Body.", *, schema: int | None = 2) -> bytes:
    lines = ["---", f"id: {note_id}"]
    if schema is not None:
        lines.append(f"kb_schema: {schema}")
    lines.extend([f"type: {kind}", f"title: {title}", "---", "", f"# {title}", "", body, ""])
    return "\n".join(lines).encode("utf-8")


def write_note(root: Path, name: str, raw: bytes) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def write_record(root: Path, record: object) -> None:
    from knot_base.domain.knowledge_codec import record_type_of

    record_type = record_type_of(record)  # type: ignore[arg-type]
    if record_type == "policy":
        relative = ".knowledge/policy.json"
    else:
        directories = {
            "source": "sources",
            "evidence": "evidence",
            "claim": "claims",
            "relation": "relations",
            "decision": "decisions",
            "transformation": "transformations",
            "event": "events",
        }
        identifier = record.id
        relative = f".knowledge/{directories[record_type]}/{identifier}.json"
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(encode_record(record), encoding="utf-8")  # type: ignore[arg-type]


def parse_document(raw: bytes, path: str = "Note.md") -> MarkdownDocument:
    parsed = PARSER.parse_document(VaultRelativePath(path), raw)
    assert isinstance(parsed, Ok)
    return parsed.value


def build_tree(raw: bytes, note_id: NoteId, path: str = "Note.md") -> DocumentTree:
    result = build_document_tree(parse_document(raw, path), raw, note_id)
    assert result.tree is not None
    return result.tree


def note_evidence(
    note_id: NoteId,
    raw: bytes,
    tree: DocumentTree,
    evidence_id: EvidenceId,
    *,
    node_id: StructuralNodeId | None = None,
    snapshot_hash: ContentHash | None = None,
) -> Evidence:
    node = (
        tree.node(node_id)
        if node_id is not None
        else next((item for item in tree.nodes if item.node_type == "block"), tree.node(tree.root_id))
    )
    return Evidence(
        id=evidence_id,
        anchor=NoteAnchor(
            note_id=note_id,
            node_id=node.node_id,
            snapshot_hash=snapshot_hash if snapshot_hash is not None else ContentHash.of_bytes(raw),
            span=node.span,
            tree_schema_version=tree.schema_version,
            parser_version=tree.parser_version,
            binding="current",
        ),
        excerpt_hash=ContentHash.of_bytes(raw[node.span.start_byte : node.span.end_byte]),
        attribution="Synthetic reviewer",
        temporal=TemporalContext(observed_at=T0),
    )


def decision_for_claim(claim: Claim, evidence: Evidence, decision_id: DecisionId) -> Decision:
    return Decision(
        id=decision_id,
        subject_kind="claim",
        subject_id=claim.id,
        subject_digest=subject_digest("claim", claim),
        evidence_digests=(EvidenceDigest(evidence.id, subject_digest("evidence", evidence)),),
        endpoint_claim_digests=(),
        outcome="accepted",
        decided_at=T0,
        actor_label="owner",
        rationale="Synthetic review.",
    )


def decision_for_relation(
    relation: Relation,
    evidence: tuple[Evidence, ...],
    decision_id: DecisionId,
    endpoint_claims: tuple[tuple[Claim, Evidence], ...] = (),
) -> Decision:
    evidence_digests = tuple(
        sorted(
            (EvidenceDigest(item.id, subject_digest("evidence", item)) for item in evidence),
            key=lambda item: item.id,
        )
    )
    endpoint_digests = tuple(
        sorted(
            (
                ClaimDigest(
                    claim.id,
                    claim_binding_digest(
                        subject_digest("claim", claim),
                        (EvidenceDigest(item.id, subject_digest("evidence", item)),),
                    ),
                )
                for claim, item in endpoint_claims
            ),
            key=lambda item: item.id,
        )
    )
    return Decision(
        id=decision_id,
        subject_kind="relation",
        subject_id=relation.id,
        subject_digest=subject_digest("relation", relation),
        evidence_digests=evidence_digests,
        endpoint_claim_digests=endpoint_digests,
        outcome="accepted",
        decided_at=T0,
        actor_label="owner",
        rationale="Synthetic review.",
    )


def scan_session(session: KnowledgeReadSession):
    scanned = session.scan(InventoryRules())
    assert isinstance(scanned, Ok), scanned.error.code
    return scanned.value


def load(root: Path, session: KnowledgeReadSession, record_input: RecordInput | None = None):
    inventory = scan_session(session)
    return load_knowledge_snapshot(
        inventory,
        session,
        PARSER,
        record_input,
        session=session,
        rules=InventoryRules(),
    )


def test_legacy_fixture_records_are_lint_only_and_unchanged() -> None:
    root = Path(__file__).parents[1] / "fixtures" / "vault"
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    with KnowledgeReadSession(root) as session:
        result = load(root, session)
    assert isinstance(result, Ok)
    snapshot = result.value
    codes = {item.code for item in snapshot.diagnostics}
    assert "legacy_record_needs_review" in codes
    assert snapshot.relations == ()
    assert snapshot.claims == ()
    assert snapshot.note(NoteId.parse("65f2f872-b9f1-4e31-81d1-51328562b089")) is not None
    after = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    assert before == after


def test_rich_vault_reports_duplicate_ids_and_missing_links_without_writing() -> None:
    root = Path(__file__).parents[1] / "fixtures" / "rich-vault"
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    with KnowledgeReadSession(root) as session:
        result = load(root, session)
    assert isinstance(result, Ok)
    codes = {item.code for item in result.value.diagnostics}
    assert "duplicate_note_id" in codes
    assert "missing_link_target" in codes
    assert result.value.note(NoteId.parse("66666666-6666-4666-8666-666666666666")) is None
    after = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    assert before == after


def build_two_hop_vault(root: Path) -> tuple[NoteId, NoteId, NoteId, RelationId, RelationId]:
    a = NoteId.parse("20000000-0000-4000-8000-000000000001")
    b = NoteId.parse("20000000-0000-4000-8000-000000000002")
    c = NoteId.parse("20000000-0000-4000-8000-000000000003")
    raw_a = note_bytes(a.value, "overview", "A", "Overview body.")
    raw_b = note_bytes(b.value, "concept", "B", "Concept body.")
    raw_c = note_bytes(c.value, "reference", "C", "Reference body.")
    write_note(root, "A.md", raw_a)
    write_note(root, "B.md", raw_b)
    write_note(root, "C.md", raw_c)
    tree_a, tree_b = build_tree(raw_a, a, "A.md"), build_tree(raw_b, b, "B.md")
    e1 = note_evidence(a, raw_a, tree_a, EvidenceId.parse("30000000-0000-4000-8000-000000000001"))
    e2 = note_evidence(b, raw_b, tree_b, EvidenceId.parse("30000000-0000-4000-8000-000000000002"))
    write_record(root, e1)
    write_record(root, e2)
    r1 = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000001"),
        source=NoteEndpoint("note", a),
        target=NoteEndpoint("note", b),
        kind="references",
        status="verified",
        epistemic_status="asserted",
        evidence_ids=(e1.id,),
        temporal=TemporalContext(observed_at=T0),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000001")),
    )
    r2 = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000002"),
        source=NoteEndpoint("note", b),
        target=NoteEndpoint("note", c),
        kind="references",
        status="verified",
        epistemic_status="asserted",
        evidence_ids=(e2.id,),
        temporal=TemporalContext(observed_at=T0),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000002")),
    )
    write_record(root, r1)
    write_record(root, decision_for_relation(r1, (e1,), DecisionId.parse("50000000-0000-4000-8000-000000000001")))
    write_record(root, r2)
    write_record(root, decision_for_relation(r2, (e2,), DecisionId.parse("50000000-0000-4000-8000-000000000002")))
    return a, b, c, r1.id, r2.id


def test_confirmed_chain_and_candidate_are_classified(tmp_path: Path) -> None:
    a, _b, c, r1, r2 = build_two_hop_vault(tmp_path)
    candidate = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000003"),
        source=NoteEndpoint("note", a),
        target=NoteEndpoint("note", c),
        kind="similar_to",
        status="inferred",
        epistemic_status="uncertain",
        evidence_ids=(EvidenceId.parse("30000000-0000-4000-8000-000000000001"),),
        temporal=TemporalContext(observed_at=T0),
        publication=Publication("unreviewed"),
    )
    write_record(tmp_path, candidate)
    with KnowledgeReadSession(tmp_path) as session:
        result = load(tmp_path, session)
    assert isinstance(result, Ok)
    snapshot = result.value
    assert [item.id for item in snapshot.confirmed_relations()] == [r1, r2]
    assert [item.id for item in snapshot.candidate_relations()] == [candidate.id]
    assert snapshot.state_of("relation", candidate.id.value) == "candidate"
    assert snapshot.state_of("relation", str(r1)) == "confirmed"
    assert snapshot.content_digest == snapshot.revision


def test_changed_claim_content_under_the_same_id_invalidates_its_decision(tmp_path: Path) -> None:
    a, _b, _c, _r1, _r2 = build_two_hop_vault(tmp_path)
    raw = (tmp_path / "A.md").read_bytes()
    tree = build_tree(raw, a, "A.md")
    evidence = note_evidence(a, raw, tree, EvidenceId.parse("30000000-0000-4000-8000-000000000004"))
    write_record(tmp_path, evidence)
    claim = Claim(
        id=ClaimId.parse("10000000-0000-4000-8000-000000000001"),
        note_id=a,
        statement="Original statement.",
        origin="human_statement",
        epistemic_status="asserted",
        evidence_ids=(evidence.id,),
        temporal=TemporalContext(observed_at=T0),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000003")),
    )
    write_record(tmp_path, claim)
    write_record(
        tmp_path, decision_for_claim(claim, evidence, DecisionId.parse("50000000-0000-4000-8000-000000000003"))
    )
    # Rewrite the same claim ID with different content while retaining the old decision.
    changed = Claim(
        id=claim.id,
        note_id=claim.note_id,
        statement="Changed statement.",
        origin=claim.origin,
        epistemic_status=claim.epistemic_status,
        evidence_ids=claim.evidence_ids,
        temporal=claim.temporal,
        publication=claim.publication,
    )
    write_record(tmp_path, changed)
    with KnowledgeReadSession(tmp_path) as session:
        result = load(tmp_path, session)
    assert isinstance(result, Ok)
    assert result.value.state_of("claim", claim.id.value) == "quarantined"
    assert any(item.code == "invalid_verification" for item in result.value.diagnostics)


def test_stale_note_anchor_is_reported_and_not_confirmed(tmp_path: Path) -> None:
    a, b, _c, _r1, _r2 = build_two_hop_vault(tmp_path)
    raw = (tmp_path / "A.md").read_bytes()
    tree = build_tree(raw, a, "A.md")
    stale = note_evidence(
        a,
        raw,
        tree,
        EvidenceId.parse("30000000-0000-4000-8000-000000000005"),
        snapshot_hash=ContentHash.of_bytes(b"old snapshot"),
    )
    write_record(tmp_path, stale)
    relation = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000005"),
        source=NoteEndpoint("note", a),
        target=NoteEndpoint("note", b),
        kind="references",
        status="verified",
        epistemic_status="asserted",
        evidence_ids=(stale.id,),
        temporal=TemporalContext(observed_at=T0),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000005")),
    )
    write_record(tmp_path, relation)
    write_record(
        tmp_path,
        decision_for_relation(relation, (stale,), DecisionId.parse("50000000-0000-4000-8000-000000000005")),
    )
    with KnowledgeReadSession(tmp_path) as session:
        result = load(tmp_path, session)
    assert isinstance(result, Ok)
    codes = {item.code for item in result.value.diagnostics}
    assert "stale_source_anchor" in codes
    assert result.value.state_of("relation", relation.id.value) == "quarantined"


def test_duplicate_uuids_quarantine_every_member(tmp_path: Path) -> None:
    same = "20000000-0000-4000-8000-000000000001"
    write_note(tmp_path, "A.md", note_bytes(same, "concept", "A"))
    write_note(tmp_path, "B.md", note_bytes(same, "concept", "B"))
    with KnowledgeReadSession(tmp_path) as session:
        result = load(tmp_path, session)
    assert isinstance(result, Ok)
    assert result.value.note(NoteId.parse(same)) is None
    assert any(item.code == "duplicate_note_id" and item.severity == "blocking" for item in result.value.diagnostics)


def test_supersession_cycles_are_quarantined(tmp_path: Path) -> None:
    a, b, _c, _r1, _r2 = build_two_hop_vault(tmp_path)
    raw_a = (tmp_path / "A.md").read_bytes()
    raw_b = (tmp_path / "B.md").read_bytes()
    tree_a, tree_b = build_tree(raw_a, a, "A.md"), build_tree(raw_b, b, "B.md")
    e1 = note_evidence(a, raw_a, tree_a, EvidenceId.parse("30000000-0000-4000-8000-000000000006"))
    e2 = note_evidence(b, raw_b, tree_b, EvidenceId.parse("30000000-0000-4000-8000-000000000007"))
    write_record(tmp_path, e1)
    write_record(tmp_path, e2)
    claim_a = Claim(
        id=ClaimId.parse("10000000-0000-4000-8000-000000000006"),
        note_id=a,
        statement="Claim A.",
        origin="human_statement",
        epistemic_status="asserted",
        evidence_ids=(e1.id,),
        temporal=TemporalContext(observed_at=T0),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000006")),
    )
    claim_b = Claim(
        id=ClaimId.parse("10000000-0000-4000-8000-000000000007"),
        note_id=b,
        statement="Claim B.",
        origin="human_statement",
        epistemic_status="asserted",
        evidence_ids=(e2.id,),
        temporal=TemporalContext(observed_at=T0),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000007")),
    )
    write_record(tmp_path, claim_a)
    write_record(tmp_path, claim_b)
    write_record(tmp_path, decision_for_claim(claim_a, e1, DecisionId.parse("50000000-0000-4000-8000-000000000006")))
    write_record(tmp_path, decision_for_claim(claim_b, e2, DecisionId.parse("50000000-0000-4000-8000-000000000007")))

    first = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000006"),
        source=ClaimEndpoint("claim", claim_a.id),
        target=ClaimEndpoint("claim", claim_b.id),
        kind="supersedes",
        status="verified",
        epistemic_status="asserted",
        evidence_ids=(e1.id,),
        temporal=TemporalContext(observed_at=T0),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000008")),
    )
    second = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000007"),
        source=ClaimEndpoint("claim", claim_b.id),
        target=ClaimEndpoint("claim", claim_a.id),
        kind="supersedes",
        status="verified",
        epistemic_status="asserted",
        evidence_ids=(e2.id,),
        temporal=TemporalContext(observed_at=T0),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000009")),
    )
    write_record(tmp_path, first)
    write_record(
        tmp_path,
        decision_for_relation(
            first,
            (e1,),
            DecisionId.parse("50000000-0000-4000-8000-000000000008"),
            endpoint_claims=((claim_a, e1), (claim_b, e2)),
        ),
    )
    write_record(tmp_path, second)
    write_record(
        tmp_path,
        decision_for_relation(
            second,
            (e2,),
            DecisionId.parse("50000000-0000-4000-8000-000000000009"),
            endpoint_claims=((claim_a, e1), (claim_b, e2)),
        ),
    )
    with KnowledgeReadSession(tmp_path) as session:
        result = load(tmp_path, session)
    assert isinstance(result, Ok)
    assert result.value.state_of("relation", first.id.value) == "quarantined"
    assert result.value.state_of("relation", second.id.value) == "quarantined"


def test_supersedes_requires_observed_at_and_newer_source(tmp_path: Path) -> None:
    a, b, _c, _r1, _r2 = build_two_hop_vault(tmp_path)
    raw_a = (tmp_path / "A.md").read_bytes()
    raw_b = (tmp_path / "B.md").read_bytes()
    tree_a, tree_b = build_tree(raw_a, a, "A.md"), build_tree(raw_b, b, "B.md")
    e1 = note_evidence(a, raw_a, tree_a, EvidenceId.parse("30000000-0000-4000-8000-000000000006"))
    e2 = note_evidence(b, raw_b, tree_b, EvidenceId.parse("30000000-0000-4000-8000-000000000007"))
    write_record(tmp_path, e1)
    write_record(tmp_path, e2)
    older = Claim(
        id=ClaimId.parse("10000000-0000-4000-8000-000000000006"),
        note_id=a,
        statement="Older claim.",
        origin="human_statement",
        epistemic_status="asserted",
        evidence_ids=(e1.id,),
        temporal=TemporalContext(observed_at="2026-01-01T00:00:00Z"),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000006")),
    )
    newer = Claim(
        id=ClaimId.parse("10000000-0000-4000-8000-000000000007"),
        note_id=b,
        statement="Newer claim.",
        origin="human_statement",
        epistemic_status="asserted",
        evidence_ids=(e2.id,),
        temporal=TemporalContext(observed_at="2026-02-01T00:00:00Z"),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000007")),
    )
    write_record(tmp_path, older)
    write_record(tmp_path, newer)
    write_record(tmp_path, decision_for_claim(older, e1, DecisionId.parse("50000000-0000-4000-8000-000000000006")))
    write_record(tmp_path, decision_for_claim(newer, e2, DecisionId.parse("50000000-0000-4000-8000-000000000007")))

    wrong_direction = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000006"),
        source=ClaimEndpoint("claim", older.id),
        target=ClaimEndpoint("claim", newer.id),
        kind="supersedes",
        status="verified",
        epistemic_status="asserted",
        evidence_ids=(e1.id,),
        temporal=TemporalContext(observed_at="2026-02-02T00:00:00Z"),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000008")),
    )
    missing_observed_at = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000007"),
        source=ClaimEndpoint("claim", newer.id),
        target=ClaimEndpoint("claim", older.id),
        kind="supersedes",
        status="verified",
        epistemic_status="asserted",
        evidence_ids=(e2.id,),
        temporal=TemporalContext(),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000009")),
    )
    write_record(tmp_path, wrong_direction)
    write_record(
        tmp_path,
        decision_for_relation(
            wrong_direction,
            (e1,),
            DecisionId.parse("50000000-0000-4000-8000-000000000008"),
            endpoint_claims=((older, e1), (newer, e2)),
        ),
    )
    write_record(tmp_path, missing_observed_at)
    write_record(
        tmp_path,
        decision_for_relation(
            missing_observed_at,
            (e2,),
            DecisionId.parse("50000000-0000-4000-8000-000000000009"),
            endpoint_claims=((older, e1), (newer, e2)),
        ),
    )

    with KnowledgeReadSession(tmp_path) as session:
        result = load(tmp_path, session)
    assert isinstance(result, Ok)
    assert result.value.state_of("relation", wrong_direction.id.value) == "quarantined"
    assert result.value.state_of("relation", missing_observed_at.id.value) == "quarantined"


def test_root_replacement_is_detected_before_output(tmp_path: Path) -> None:
    build_two_hop_vault(tmp_path)
    moved = tmp_path.with_name(tmp_path.name + "-moved")
    with KnowledgeReadSession(tmp_path) as session:
        inventory = scan_session(session)
        tmp_path.rename(moved)
        tmp_path.mkdir()
        result = load_knowledge_snapshot(inventory, session, PARSER, session=session, rules=InventoryRules())
        assert isinstance(result, Err)
        assert result.error.code == "STALE_REVISION"
    shutil.rmtree(tmp_path, ignore_errors=True)
    moved.rename(tmp_path)


def test_same_size_note_edit_between_scan_and_read_is_stale(tmp_path: Path) -> None:
    build_two_hop_vault(tmp_path)
    with KnowledgeReadSession(tmp_path) as session:
        inventory = scan_session(session)
        target = tmp_path / "A.md"
        raw = target.read_bytes()
        target.write_bytes(raw.replace(b"Overview body.", b"Overwiew body."))
        result = load_knowledge_snapshot(inventory, session, PARSER, session=session, rules=InventoryRules())
        assert isinstance(result, Err)
        assert result.error.code == "STALE_REVISION"


def test_read_budget_breach_fails_closed(tmp_path: Path) -> None:
    build_two_hop_vault(tmp_path)
    with KnowledgeReadSession(tmp_path, budget=ReadBudget(limit=1)) as session:
        result = session.scan(InventoryRules())
        assert isinstance(result, Err)
        assert result.error.code == "INVALID_ARGUMENT"


def test_untrusted_claim_marked_accepted_without_decision_is_not_confirmed(tmp_path: Path) -> None:
    # A hand-written record cannot acquire approval by claiming accepted publication.
    a, _b, _c, _r1, _r2 = build_two_hop_vault(tmp_path)
    raw = (tmp_path / "A.md").read_bytes()
    tree = build_tree(raw, a, "A.md")
    evidence = note_evidence(a, raw, tree, EvidenceId.parse("30000000-0000-4000-8000-000000000008"))
    write_record(tmp_path, evidence)
    claim = Claim(
        id=ClaimId.parse("10000000-0000-4000-8000-000000000008"),
        note_id=a,
        statement="Untrusted.",
        origin="agent_suggestion",
        epistemic_status="asserted",
        evidence_ids=(evidence.id,),
        temporal=TemporalContext(observed_at=T0),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000010")),
    )
    write_record(tmp_path, claim)
    write_record(
        tmp_path, decision_for_claim(claim, evidence, DecisionId.parse("50000000-0000-4000-8000-000000000010"))
    )
    with KnowledgeReadSession(tmp_path) as session:
        result = load(tmp_path, session)
    assert isinstance(result, Ok)
    assert result.value.state_of("claim", claim.id.value) == "quarantined"
    assert any(item.code == "invalid_verification" for item in result.value.diagnostics)


def test_interchange_records_are_used_without_destination_metadata(tmp_path: Path) -> None:
    build_two_hop_vault(tmp_path)
    a = NoteId.parse("20000000-0000-4000-8000-000000000001")
    raw_b = (tmp_path / "B.md").read_bytes()
    tree_b = build_tree(raw_b, NoteId.parse("20000000-0000-4000-8000-000000000002"), "B.md")
    evidence = note_evidence(
        NoteId.parse("20000000-0000-4000-8000-000000000002"),
        raw_b,
        tree_b,
        EvidenceId.parse("30000000-0000-4000-8000-000000000009"),
    )
    wire = RecordInput(
        kind="interchange",
        records=(
            (
                VaultRelativePath(".knowledge/evidence/30000000-0000-4000-8000-000000000009.json"),
                encode_record(evidence),
            ),
        ),
    )
    # Remove the destination metadata to prove the wire input is the sole metadata source.
    shutil.rmtree(tmp_path / ".knowledge")
    with KnowledgeReadSession(tmp_path) as session:
        result = load(tmp_path, session, wire)
    assert isinstance(result, Ok)
    assert result.value.evidence_item(evidence.id) is not None
    assert a.value in {note.id.value for note in result.value.notes}


def test_inspect_evidence_returns_exact_excerpt_only_on_request(tmp_path: Path) -> None:
    _a, _b, _c, _r1, _r2 = build_two_hop_vault(tmp_path)
    evidence_id = EvidenceId.parse("30000000-0000-4000-8000-000000000001")
    with KnowledgeReadSession(tmp_path) as session:
        result = load(tmp_path, session)
        assert isinstance(result, Ok)
        snapshot = result.value
        without = inspect_evidence(snapshot, evidence_id, include_excerpt=False, reader=session, parser=PARSER)
        assert without.state == "current"
        assert without.excerpt is None
        with_text = inspect_evidence(snapshot, evidence_id, include_excerpt=True, reader=session, parser=PARSER)
        assert with_text.excerpt is not None
        assert with_text.excerpt.state == "ok"
        assert with_text.excerpt.text is not None
        assert "Overview body." in with_text.excerpt.text
        missing = inspect_evidence(
            snapshot,
            EvidenceId.parse("30000000-0000-4000-8000-000000000099"),
            include_excerpt=True,
            reader=session,
            parser=PARSER,
        )
        assert missing.state == "missing"
