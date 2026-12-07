from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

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
    Policy,
    ProvenanceEventId,
    Publication,
    Relation,
    RelationId,
    TemporalContext,
    TransformationId,
)
from knot_base.domain.knowledge_codec import (
    MAX_RECORD_BYTES,
    Interchange,
    InterchangeRecord,
    InterchangeSnapshot,
    LegacyView,
    RecordRefusal,
    claim_binding_digest,
    contains_conflict_markers,
    decode_interchange,
    decode_record,
    encode_interchange,
    encode_record,
    subject_digest,
)
from knot_base.domain.provenance import (
    Evidence,
    NoteAnchor,
    ProvenanceEvent,
    Source,
    SourceAnchor,
    TransformationMap,
    VaultPathOrigin,
)
from knot_base.domain.records import ByteSpan, SectionLabel, SourceRef
from knot_base.domain.sources import source_id_for
from knot_base.domain.structure import SourceSpan

FIXTURES = Path(__file__).parents[1] / "fixtures" / "vault" / ".knowledge"

NOTE = NoteId.parse("20000000-0000-4000-8000-000000000001")
OTHER_NOTE = NoteId.parse("20000000-0000-4000-8000-000000000002")
CLAIM_ID = ClaimId.parse("10000000-0000-4000-8000-000000000001")
OTHER_CLAIM_ID = ClaimId.parse("10000000-0000-4000-8000-000000000002")
RELATION_ID = RelationId.parse("40000000-0000-4000-8000-000000000001")
EVIDENCE_ID = EvidenceId.parse("30000000-0000-4000-8000-000000000001")
OTHER_EVIDENCE_ID = EvidenceId.parse("30000000-0000-4000-8000-000000000002")
DECISION_ID = DecisionId.parse("50000000-0000-4000-8000-000000000001")
TRANSFORMATION_ID = TransformationId.parse("60000000-0000-4000-8000-000000000001")
EVENT_ID = ProvenanceEventId.parse("70000000-0000-4000-8000-000000000001")

SOURCE_HASH = ContentHash.of_bytes(b"source body")
SOURCE_ID = source_id_for(SOURCE_HASH, "text/markdown")
NOTE_HASH = ContentHash.of_bytes(b"# Note\n")
SPAN = SourceSpan(0, 7, 1, 2, 0, 0)
UNREVIEWED = Publication("unreviewed")
ACCEPTED = Publication("accepted", DECISION_ID)


def source() -> Source:
    return Source(
        SourceRef(SOURCE_ID, SOURCE_HASH, "text/markdown", 11),
        VaultPathOrigin("vault_path", VaultRelativePath("sources/body.md")),
        None,
        "Fixture owner",
        "2026-12-07T00:00:00Z",
    )


def evidence() -> Evidence:
    return Evidence(
        id=EVIDENCE_ID,
        anchor=NoteAnchor(
            note_id=NOTE,
            node_id=StructuralNodeId("node"),
            snapshot_hash=NOTE_HASH,
            span=SPAN,
            tree_schema_version=1,
            parser_version="parser-v1",
            binding="current",
        ),
        excerpt_hash=ContentHash.of_bytes(b"# Note"),
        attribution="Fixture owner",
        temporal=TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        attachments=(VaultRelativePath("assets/specimen.png"),),
        confidence=0.75,
    )


def source_evidence() -> Evidence:
    return Evidence(
        id=OTHER_EVIDENCE_ID,
        anchor=SourceAnchor(
            SOURCE_ID,
            SOURCE_HASH,
            ByteSpan(0, 6),
            SectionLabel("Intro"),
        ),
        excerpt_hash=ContentHash.of_bytes(b"source"),
        attribution="Fixture owner",
        temporal=TemporalContext(),
    )


def claim(publication: Publication = UNREVIEWED) -> Claim:
    return Claim(
        id=CLAIM_ID,
        note_id=NOTE,
        statement="A measured statement.",
        origin="source_assertion",
        epistemic_status="asserted",
        evidence_ids=(EVIDENCE_ID,),
        temporal=TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        publication=publication,
    )


def relation(publication: Publication = UNREVIEWED) -> Relation:
    return Relation(
        id=RELATION_ID,
        source=NoteEndpoint("note", NOTE),
        target=ClaimEndpoint("claim", CLAIM_ID),
        kind="references",
        status="verified",
        epistemic_status="asserted",
        evidence_ids=(EVIDENCE_ID,),
        temporal=TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        publication=publication,
    )


def decision() -> Decision:
    return Decision(
        id=DECISION_ID,
        subject_kind="relation",
        subject_id=RELATION_ID,
        subject_digest=subject_digest("relation", relation()),
        evidence_digests=(EvidenceDigest(EVIDENCE_ID, ContentHash.of_bytes(b"evidence")),),
        endpoint_claim_digests=(ClaimDigest(CLAIM_ID, subject_digest("claim", claim())),),
        outcome="accepted",
        decided_at="2026-12-07T00:00:00Z",
        actor_label="owner",
        rationale="Reviewed the exact excerpt.",
    )


def transformation() -> TransformationMap:
    return TransformationMap(
        id=TRANSFORMATION_ID,
        inputs=(EVIDENCE_ID,),
        outputs=(OTHER_EVIDENCE_ID,),
        operation="split",
        decision_id=DECISION_ID,
    )


def event() -> ProvenanceEvent:
    return ProvenanceEvent(
        id=EVENT_ID,
        event_kind="reviewed",
        subject_kind="relation",
        subject_id=RELATION_ID,
        occurred_at="2026-12-07T00:00:00Z",
        evidence_ids=(EVIDENCE_ID,),
        transformation_id=TRANSFORMATION_ID,
        decision_id=DECISION_ID,
    )


def policy() -> Policy:
    return Policy("vault", True, True, "Preserve originals and require approval.")


def record_path(record: object) -> VaultRelativePath:
    if isinstance(record, Source):
        return VaultRelativePath(f".knowledge/sources/{record.ref.id}.json")
    if isinstance(record, Policy):
        return VaultRelativePath(".knowledge/policy.json")
    if isinstance(record, Evidence):
        return VaultRelativePath(f".knowledge/evidence/{record.id}.json")
    if isinstance(record, Claim):
        return VaultRelativePath(f".knowledge/claims/{record.id}.json")
    if isinstance(record, Relation):
        return VaultRelativePath(f".knowledge/relations/{record.id}.json")
    if isinstance(record, Decision):
        return VaultRelativePath(f".knowledge/decisions/{record.id}.json")
    if isinstance(record, TransformationMap):
        return VaultRelativePath(f".knowledge/transformations/{record.id}.json")
    assert isinstance(record, ProvenanceEvent)
    return VaultRelativePath(f".knowledge/events/{record.id}.json")


ROUND_TRIP = [
    source(),
    evidence(),
    source_evidence(),
    claim(),
    relation(),
    decision(),
    transformation(),
    event(),
    policy(),
]


@pytest.mark.parametrize("record", ROUND_TRIP, ids=lambda record: type(record).__name__)
def test_v2_round_trip_for_every_record_type(record: object) -> None:
    encoded = encode_record(record)  # type: ignore[arg-type]
    assert encoded.endswith("\n")
    assert "NaN" not in encoded
    decoded = decode_record(record_path(record), encoded.encode("utf-8"))
    assert decoded == record


def test_encoding_is_deterministic_and_sorted() -> None:
    first = encode_record(claim())
    second = encode_record(claim())
    assert first == second
    payload = json.loads(first)
    assert list(payload) == ["record", "record_type", "schema_version"]
    assert "\n" in first


def test_subject_digest_ignores_publication_but_not_content() -> None:
    unreviewed = relation()
    accepted = relation(ACCEPTED)
    assert subject_digest("relation", unreviewed) == subject_digest("relation", accepted)
    changed = replace(relation(), id=RelationId.parse("40000000-0000-4000-8000-000000000009"))
    assert subject_digest("relation", changed) != subject_digest("relation", unreviewed)
    with pytest.raises(ValueError, match="does not match"):
        subject_digest("claim", unreviewed)


def test_claim_binding_digest_is_order_independent() -> None:
    first = EvidenceDigest(EVIDENCE_ID, ContentHash.of_bytes(b"a"))
    second = EvidenceDigest(OTHER_EVIDENCE_ID, ContentHash.of_bytes(b"b"))
    subject = ContentHash.of_bytes(b"claim")
    assert claim_binding_digest(subject, (first, second)) == claim_binding_digest(subject, (second, first))


def test_legacy_fixture_records_are_read_only_views() -> None:
    cases = {
        "policy.json": "policy",
        "sources/src-0001.json": "source",
        "relations/0001.json": "relation",
        "decisions/0001.json": "decision",
    }
    for relative, record_type in cases.items():
        path = FIXTURES / relative
        raw = path.read_bytes()
        decoded = decode_record(VaultRelativePath(f".knowledge/{relative}"), raw)
        assert isinstance(decoded, LegacyView)
        assert decoded.record_type == record_type
        assert decoded.raw_text == raw.decode("utf-8")
        assert decoded.raw_digest == ContentHash.of_bytes(raw)
        assert decoded.code == "legacy_record_needs_review"
        assert decoded.proposed
        assert decoded.missing


def test_legacy_source_view_keeps_unknown_fields_and_previews_gaps() -> None:
    raw = (FIXTURES / "sources/src-0001.json").read_bytes()
    decoded = decode_record(VaultRelativePath(".knowledge/sources/src-0001.json"), raw)
    assert isinstance(decoded, LegacyView)
    assert "fixture_status" in decoded.retained
    proposed = dict(decoded.proposed)
    assert proposed["source_id"] == "src-0001"
    assert proposed["content_hash"] == "6a1860f572f50b7297fa2d185ce052c9287d73ae2368a0bfee5b3d6fead64118"
    assert "decision_id" not in proposed
    assert "source_uuid_namespace" in decoded.missing


def test_unknown_legacy_shape_is_quarantined() -> None:
    raw = b'{"schema_version": 1, "something": true}'
    decoded = decode_record(VaultRelativePath(".knowledge/relations/0001.json"), raw)
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "invalid_knowledge_record"


def test_unknown_schema_and_relation_type_are_classified() -> None:
    encoded = json.loads(encode_record(relation()))
    encoded["schema_version"] = 3
    decoded = decode_record(
        VaultRelativePath(".knowledge/relations/40000000-0000-4000-8000-000000000001.json"),
        json.dumps(encoded).encode(),
    )
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "unsupported_knowledge_schema"

    encoded = json.loads(encode_record(relation()))
    encoded["record"]["kind"] = "causes"
    decoded = decode_record(
        VaultRelativePath(".knowledge/relations/40000000-0000-4000-8000-000000000001.json"),
        json.dumps(encoded).encode(),
    )
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "unsupported_relation_type"


def test_invalid_timestamp_and_boolean_number_are_classified() -> None:
    encoded = json.loads(encode_record(claim()))
    encoded["record"]["temporal"]["observed_at"] = "2026-12-07"
    decoded = decode_record(
        VaultRelativePath(".knowledge/claims/10000000-0000-4000-8000-000000000001.json"),
        json.dumps(encoded).encode(),
    )
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "invalid_knowledge_timestamp"

    encoded = json.loads(encode_record(source()))
    encoded["record"]["size"] = True
    decoded = decode_record(VaultRelativePath(f".knowledge/sources/{SOURCE_ID}.json"), json.dumps(encoded).encode())
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "invalid_knowledge_record"


def test_duplicate_keys_nesting_and_nonfinite_values_are_refused() -> None:
    duplicate = b'{"schema_version":2,"schema_version":2,"record_type":"claim","record":{}}'
    decoded = decode_record(VaultRelativePath(".knowledge/claims/10000000-0000-4000-8000-000000000001.json"), duplicate)
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "invalid_knowledge_record"

    nested = b"[" * 30 + b"]" * 30
    decoded = decode_record(VaultRelativePath(".knowledge/policy.json"), nested)
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "knowledge_limit"

    nonfinite = encode_record(policy()).replace('"preserve_originals": true', '"preserve_originals": NaN')
    decoded = decode_record(VaultRelativePath(".knowledge/policy.json"), nonfinite.encode())
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "invalid_knowledge_record"


def test_conflict_markers_are_detected_only_outside_strings() -> None:
    assert contains_conflict_markers("<<<<<<< HEAD\n{}")
    assert not contains_conflict_markers('{"statement": "line\\n<<<<<<< HEAD is quoted"}')
    conflicted = b'{"schema_version": 2,\n<<<<<<< HEAD\n"record": {}\n=======\n"record": {}\n>>>>>>> other\n}'
    decoded = decode_record(VaultRelativePath(".knowledge/policy.json"), conflicted)
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "knowledge_conflict"


def test_record_size_cap_is_reported() -> None:
    decoded = decode_record(VaultRelativePath(".knowledge/policy.json"), b" " * (MAX_RECORD_BYTES + 1))
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "knowledge_limit"


def test_filename_id_mismatch_is_refused() -> None:
    encoded = encode_record(relation()).encode()
    decoded = decode_record(
        VaultRelativePath(".knowledge/relations/40000000-0000-4000-8000-000000000002.json"), encoded
    )
    assert isinstance(decoded, RecordRefusal)
    assert decoded.code == "invalid_knowledge_record"


def test_unknown_fields_are_refused() -> None:
    encoded = json.loads(encode_record(policy()))
    encoded["record"]["extra"] = "no"
    decoded = decode_record(VaultRelativePath(".knowledge/policy.json"), json.dumps(encoded).encode())
    assert isinstance(decoded, RecordRefusal)
    assert decoded.detail == "policy_unknown_field"


def test_interchange_round_trip_and_manifest_rules() -> None:
    record = InterchangeRecord(VaultRelativePath(".knowledge/policy.json"), encode_record(policy()))
    snapshots = (
        InterchangeSnapshot(VaultRelativePath("Concept.md"), NOTE_HASH),
        InterchangeSnapshot(VaultRelativePath("assets/specimen.png"), ContentHash.of_bytes(b"image")),
    )
    interchange = Interchange((record,), snapshots, (VaultRelativePath("Concept.md"),))
    encoded = encode_interchange(interchange)
    decoded = decode_interchange(encoded.encode())
    assert decoded == interchange


def test_interchange_rejects_unsorted_duplicate_and_missing_note_paths() -> None:
    first = InterchangeRecord(VaultRelativePath(".knowledge/claims/a.json"), encode_record(claim()))
    encoded = {
        "schema_version": 1,
        "records": [
            {"path": ".knowledge/claims/b.json", "raw_text": encode_record(claim())},
            {"path": ".knowledge/claims/a.json", "raw_text": encode_record(claim())},
        ],
        "snapshots": [{"path": "Note.md", "sha256": NOTE_HASH.value}],
        "note_paths": ["Note.md"],
    }
    assert isinstance(decode_interchange(json.dumps(encoded).encode()), RecordRefusal)

    encoded["records"] = [{"path": first.path.value, "raw_text": first.raw_text}]
    encoded["note_paths"] = []
    refusal = decode_interchange(json.dumps(encoded).encode())
    assert isinstance(refusal, RecordRefusal)
    assert refusal.detail == "note_paths_do_not_match_snapshots"

    encoded["note_paths"] = ["Note.md"]
    encoded["snapshots"] = [
        {"path": "Note.md", "sha256": NOTE_HASH.value},
        {"path": "Note.md", "sha256": NOTE_HASH.value},
    ]
    assert isinstance(decode_interchange(json.dumps(encoded).encode()), RecordRefusal)


def test_interchange_rejects_overlapping_paths() -> None:
    encoded = {
        "schema_version": 1,
        "records": [{"path": ".knowledge/policy.json", "raw_text": encode_record(policy())}],
        "snapshots": [
            {"path": "A.md", "sha256": NOTE_HASH.value},
            {"path": "A.md/nested.png", "sha256": NOTE_HASH.value},
        ],
        "note_paths": ["A.md"],
    }
    refusal = decode_interchange(json.dumps(encoded).encode())
    assert isinstance(refusal, RecordRefusal)
    assert refusal.detail == "overlapping_manifest_path"


def test_empty_interchange_is_refused() -> None:
    encoded = {"schema_version": 1, "records": [], "snapshots": [], "note_paths": []}
    refusal = decode_interchange(json.dumps(encoded).encode())
    assert isinstance(refusal, RecordRefusal)
    assert refusal.detail == "empty_interchange"
