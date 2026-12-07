from __future__ import annotations

import pytest

from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.knowledge import (
    NOTE_KINDS,
    PUBLICATION_STATES,
    RELATION_KINDS,
    Claim,
    ClaimDigest,
    ClaimEndpoint,
    ClaimId,
    Decision,
    DecisionId,
    EntityAlias,
    EvidenceDigest,
    EvidenceId,
    KnowledgeTrail,
    Note,
    NoteEndpoint,
    Policy,
    Publication,
    Relation,
    RelationId,
    TemporalContext,
    TrailStep,
    project_endpoint_note,
)

NOTE_ID = NoteId.parse("20000000-0000-4000-8000-000000000001")
OTHER_NOTE_ID = NoteId.parse("20000000-0000-4000-8000-000000000002")
CLAIM_ID = ClaimId.parse("10000000-0000-4000-8000-000000000001")
OTHER_CLAIM_ID = ClaimId.parse("10000000-0000-4000-8000-000000000002")
RELATION_ID = RelationId.parse("40000000-0000-4000-8000-000000000001")
EVIDENCE_ID = EvidenceId.parse("30000000-0000-4000-8000-000000000001")
OTHER_EVIDENCE_ID = EvidenceId.parse("30000000-0000-4000-8000-000000000002")
DECISION_ID = DecisionId.parse("50000000-0000-4000-8000-000000000001")
HASH = ContentHash.of_bytes(b"note bytes")
EVIDENCE_HASH = ContentHash.of_bytes(b"evidence bytes")
PATH = VaultRelativePath("Concept.md")
UNREVIEWED = Publication("unreviewed")


def note(**overrides: object) -> Note:
    values: dict[str, object] = {
        "id": NOTE_ID,
        "kind": "concept",
        "title": "Concept",
        "path": PATH,
        "snapshot_hash": HASH,
        "aliases": (),
    }
    values.update(overrides)
    return Note(**values)  # type: ignore[arg-type]


def claim(**overrides: object) -> Claim:
    values: dict[str, object] = {
        "id": CLAIM_ID,
        "note_id": NOTE_ID,
        "statement": "Water boils at 100 C at sea level.",
        "origin": "human_statement",
        "epistemic_status": "asserted",
        "evidence_ids": (EVIDENCE_ID,),
        "temporal": TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        "publication": UNREVIEWED,
    }
    values.update(overrides)
    return Claim(**values)  # type: ignore[arg-type]


def decision(**overrides: object) -> Decision:
    values: dict[str, object] = {
        "id": DECISION_ID,
        "subject_kind": "claim",
        "subject_id": CLAIM_ID,
        "subject_digest": HASH,
        "evidence_digests": (EvidenceDigest(EVIDENCE_ID, EVIDENCE_HASH),),
        "endpoint_claim_digests": (),
        "outcome": "accepted",
        "decided_at": "2026-12-07T00:00:00Z",
        "actor_label": "owner",
        "rationale": "Checked against the archived source.",
    }
    values.update(overrides)
    return Decision(**values)  # type: ignore[arg-type]


def relation(**overrides: object) -> Relation:
    values: dict[str, object] = {
        "id": RELATION_ID,
        "source": NoteEndpoint("note", NOTE_ID),
        "target": NoteEndpoint("note", OTHER_NOTE_ID),
        "kind": "references",
        "status": "explicit",
        "epistemic_status": "asserted",
        "evidence_ids": (EVIDENCE_ID,),
        "temporal": TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        "publication": UNREVIEWED,
    }
    values.update(overrides)
    return Relation(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", sorted(NOTE_KINDS))
def test_every_note_kind_is_typed(kind: str) -> None:
    assert note(kind=kind).kind == kind


def test_unknown_note_kind_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown note kind"):
        note(kind="blogpost")


def test_note_ids_and_claim_ids_are_disjoint_namespaces() -> None:
    assert str(CLAIM_ID) == "10000000-0000-4000-8000-000000000001"
    assert ClaimId.parse(str(CLAIM_ID)) == CLAIM_ID
    assert RelationId.parse(str(CLAIM_ID)) != ClaimId.parse(str(CLAIM_ID))
    assert ClaimId.parse(str(CLAIM_ID)) != RelationId.parse(str(CLAIM_ID))


@pytest.mark.parametrize(
    "raw",
    [
        "10000000-0000-4000-8000-00000000000A",
        "00000000-0000-0000-0000-000000000000",
        "10000000-0000-1000-8000-000000000001",
        "not-a-uuid",
    ],
)
def test_knowledge_ids_require_canonical_lowercase_uuid4(raw: str) -> None:
    with pytest.raises(ValueError, match="canonical lowercase UUIDv4"):
        ClaimId.parse(raw)


def test_alias_is_scoped_to_one_note() -> None:
    alias = EntityAlias(NOTE_ID, "Measurement atlas")
    assert alias.note_id == NOTE_ID
    with pytest.raises(ValueError, match="single-line label"):
        EntityAlias(NOTE_ID, "Measurement\natlas")


def test_supports_requires_claim_endpoints() -> None:
    with pytest.raises(ValueError, match="requires claim endpoints"):
        relation(kind="supports")
    supported = relation(
        kind="supports",
        source=ClaimEndpoint("claim", CLAIM_ID),
        target=ClaimEndpoint("claim", OTHER_CLAIM_ID),
    )
    assert supported.kind == "supports"


def test_supersedes_requires_claim_endpoints() -> None:
    with pytest.raises(ValueError, match="requires claim endpoints"):
        relation(kind="supersedes")
    superseded = relation(
        kind="supersedes",
        source=ClaimEndpoint("claim", OTHER_CLAIM_ID),
        target=ClaimEndpoint("claim", CLAIM_ID),
    )
    assert superseded.kind == "supersedes"


def test_self_relation_is_rejected() -> None:
    with pytest.raises(ValueError, match="cannot target itself"):
        relation(target=NoteEndpoint("note", NOTE_ID))


def test_ordinary_cross_reference_cycles_are_allowed() -> None:
    forward = relation()
    reverse = relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000002"),
        source=NoteEndpoint("note", OTHER_NOTE_ID),
        target=NoteEndpoint("note", NOTE_ID),
    )
    assert forward.source == reverse.target
    assert reverse.source == forward.target


def test_symmetric_kinds_are_marked() -> None:
    assert relation(
        kind="contradicts", source=ClaimEndpoint("claim", CLAIM_ID), target=ClaimEndpoint("claim", OTHER_CLAIM_ID)
    ).symmetric
    assert relation(kind="similar_to").symmetric
    assert not relation(kind="references").symmetric


def test_status_publication_and_epistemic_axes_are_independent() -> None:
    accepted = Publication("accepted", DECISION_ID)
    item = relation(
        kind="supports",
        source=ClaimEndpoint("claim", CLAIM_ID),
        target=ClaimEndpoint("claim", OTHER_CLAIM_ID),
        status="inferred",
        epistemic_status="disputed",
        publication=accepted,
    )
    assert item.status == "inferred"
    assert item.epistemic_status == "disputed"
    assert item.publication == accepted
    agent_claim = claim(origin="agent_suggestion", epistemic_status="uncertain", publication=accepted)
    assert agent_claim.origin == "agent_suggestion"


def test_publication_requires_a_decision_except_when_unreviewed() -> None:
    assert set(PUBLICATION_STATES) == {"unreviewed", "accepted", "rejected"}
    with pytest.raises(ValueError, match="requires a decision"):
        Publication("accepted")
    with pytest.raises(ValueError, match="cannot reference a decision"):
        Publication("unreviewed", DECISION_ID)


def test_every_relation_kind_is_accepted() -> None:
    for kind in sorted(RELATION_KINDS):
        endpoints: dict[str, object] = {}
        if kind in {"supports", "contradicts", "supersedes"}:
            endpoints = {
                "source": ClaimEndpoint("claim", CLAIM_ID),
                "target": ClaimEndpoint("claim", OTHER_CLAIM_ID),
            }
        assert relation(kind=kind, **endpoints).kind == kind


def test_temporal_context_normalizes_and_orders_validity() -> None:
    context = TemporalContext(
        observed_at="2026-12-07T01:02:03.500Z",
        valid_from="2026-12-07T00:00:00Z",
        valid_until="2026-12-08T00:00:00Z",
        software="knot-base",
        version="0.1.0",
    )
    assert context.observed_at == "2026-12-07T01:02:03.500000Z"
    assert context.valid_from == "2026-12-07T00:00:00Z"
    assert context.observation_key() is not None
    assert context.validity()[0] is not None
    assert not context.unfiltered


def test_temporal_context_rejects_equal_or_reversed_validity() -> None:
    with pytest.raises(ValueError, match="earlier than valid_until"):
        TemporalContext(valid_from="2026-12-07T00:00:00Z", valid_until="2026-12-07T00:00:00Z")
    with pytest.raises(ValueError, match="earlier than valid_until"):
        TemporalContext(valid_from="2026-12-08T00:00:00Z", valid_until="2026-12-07T00:00:00Z")


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-07",
        "2026-12-07T00:00:00+00:00",
        "2026-12-07 00:00:00Z",
        "2026-02-30T00:00:00Z",
        "2026-12-07T24:00:00Z",
    ],
)
def test_temporal_context_rejects_malformed_utc(value: str) -> None:
    with pytest.raises(ValueError):
        TemporalContext(observed_at=value)


def test_observation_and_validity_are_independent() -> None:
    observed_only = TemporalContext(observed_at="2026-12-07T00:00:00Z")
    validity_only = TemporalContext(valid_from="2020-01-01T00:00:00Z", valid_until="2021-01-01T00:00:00Z")
    assert observed_only.valid_from is None
    assert validity_only.observed_at is None


def test_software_and_version_must_be_paired() -> None:
    with pytest.raises(ValueError, match="provided together"):
        TemporalContext(software="knot-base")
    with pytest.raises(ValueError, match="provided together"):
        TemporalContext(version="0.1.0")


def test_claim_evidence_ids_are_sorted_and_unique() -> None:
    with pytest.raises(ValueError, match="must be sorted"):
        claim(evidence_ids=(OTHER_EVIDENCE_ID, EVIDENCE_ID))
    with pytest.raises(ValueError, match="must be unique"):
        claim(evidence_ids=(EVIDENCE_ID, EVIDENCE_ID))


def test_decision_digest_lists_are_sorted_and_bound_to_subject_kind() -> None:
    digests = (
        EvidenceDigest(EVIDENCE_ID, EVIDENCE_HASH),
        EvidenceDigest(OTHER_EVIDENCE_ID, ContentHash.of_bytes(b"other")),
    )
    assert decision(evidence_digests=digests).subject_kind == "claim"
    with pytest.raises(ValueError, match="sorted by id"):
        decision(evidence_digests=tuple(reversed(digests)))
    with pytest.raises(ValueError, match="requires a relation id"):
        decision(subject_kind="relation")
    with pytest.raises(ValueError, match="cannot carry endpoint claim digests"):
        decision(endpoint_claim_digests=(ClaimDigest(OTHER_CLAIM_ID, HASH),))


def test_policy_cannot_relax_the_safety_floor() -> None:
    policy = Policy("vault", True, True, "Preserve originals and require approval.")
    assert policy.human_approval_required
    with pytest.raises(ValueError, match="preserve originals"):
        Policy("vault", False, True, "summary")
    with pytest.raises(ValueError, match="human approval"):
        Policy("vault", True, False, "summary")


def test_trail_preserves_step_order() -> None:
    trail = KnowledgeTrail(
        NOTE_ID,
        (
            TrailStep(OTHER_NOTE_ID, "Read the principle.", (EVIDENCE_ID,)),
            TrailStep(NOTE_ID, "Then the overview.", ()),
        ),
    )
    assert [step.target_note_id for step in trail.steps] == [OTHER_NOTE_ID, NOTE_ID]


def test_claim_endpoints_project_to_their_owning_note() -> None:
    assert project_endpoint_note(NoteEndpoint("note", NOTE_ID), {}) == NOTE_ID
    assert project_endpoint_note(ClaimEndpoint("claim", CLAIM_ID), {CLAIM_ID: NOTE_ID}) == NOTE_ID
    with pytest.raises(KeyError):
        project_endpoint_note(ClaimEndpoint("claim", CLAIM_ID), {})
