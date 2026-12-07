from __future__ import annotations

from random import Random

from knot_base.adapters.knowledge_graph import InMemoryKnowledgeGraph
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.application.knowledge_queries import resolve_entity, review_candidates
from knot_base.application.knowledge_snapshot import Classification, KnowledgeSnapshot
from knot_base.domain.identity import ContentHash, NoteId, Revision, SourceId, VaultRelativePath
from knot_base.domain.knowledge import (
    Claim,
    ClaimEndpoint,
    ClaimId,
    DecisionId,
    EntityAlias,
    EvidenceId,
    Note,
    NoteEndpoint,
    Publication,
    Relation,
    RelationId,
    RelationKind,
    TemporalContext,
)
from knot_base.domain.knowledge_graph import GraphQuery
from knot_base.domain.links import LinkContext, build_link_context
from knot_base.domain.provenance import Evidence, SourceAnchor
from knot_base.domain.records import ByteSpan
from knot_base.domain.results import Ok
from knot_base.domain.vault import InventoryEntry, VaultInventory

REV = Revision("revision-1")
OTHER_REV = Revision("revision-2")
A = NoteId.parse("20000000-0000-4000-8000-000000000001")
B = NoteId.parse("20000000-0000-4000-8000-000000000002")
C = NoteId.parse("20000000-0000-4000-8000-000000000003")
D = NoteId.parse("20000000-0000-4000-8000-000000000004")
CLAIM_A = ClaimId.parse("10000000-0000-4000-8000-000000000001")
E1 = EvidenceId.parse("30000000-0000-4000-8000-000000000001")
E2 = EvidenceId.parse("30000000-0000-4000-8000-000000000002")


def relation(
    identifier: int,
    source: NoteEndpoint | ClaimEndpoint,
    target: NoteEndpoint | ClaimEndpoint,
    *,
    kind: RelationKind = "references",
    temporal: TemporalContext | None = None,
    evidence: tuple[EvidenceId, ...] = (E1,),
) -> Relation:
    return Relation(
        id=RelationId.parse(f"40000000-0000-4000-8000-{identifier:012d}"),
        source=source,
        target=target,
        kind=kind,
        status="verified",
        epistemic_status="asserted",
        evidence_ids=evidence,
        temporal=temporal if temporal is not None else TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        publication=Publication("unreviewed"),
    )


def note(note_id: NoteId) -> NoteEndpoint:
    return NoteEndpoint("note", note_id)


def query(**overrides: object) -> GraphQuery:
    values: dict[str, object] = {"at": REV, "direction": "out"}
    values.update(overrides)
    return GraphQuery(**values)  # type: ignore[arg-type]


def chain() -> tuple[Relation, ...]:
    return (
        relation(1, note(A), note(B), kind="references"),
        relation(2, note(B), note(C), kind="depends_on"),
        relation(3, note(C), note(D), kind="part_of"),
    )


def test_outgoing_incoming_and_both_directions() -> None:
    graph = InMemoryKnowledgeGraph(REV, chain())
    outgoing = graph.neighbors(note(A), query(direction="out"))
    incoming = graph.neighbors(note(B), query(direction="in"))
    assert isinstance(outgoing.value, object)
    assert [item.endpoint for item in outgoing.value.items] == [note(B)]
    assert [item.endpoint for item in incoming.value.items] == [note(A)]
    assert graph.neighbors(note(B), query(direction="out")).value.items[0].endpoint == note(C)


def test_symmetric_relations_are_traversed_either_way_with_reverse_marker() -> None:
    graph = InMemoryKnowledgeGraph(REV, (relation(10, note(B), note(C), kind="similar_to"),))
    forward = graph.neighbors(note(B), query(direction="out"))
    reverse = graph.neighbors(note(C), query(direction="out"))
    assert forward.value.items[0].direction == "forward"
    assert forward.value.items[0].endpoint == note(C)
    assert reverse.value.items[0].direction == "reverse"
    assert reverse.value.items[0].endpoint == note(B)


def test_identical_headings_do_not_alias_identity() -> None:
    graph = InMemoryKnowledgeGraph(
        REV,
        (
            relation(20, note(A), note(B), kind="references"),
            relation(21, note(C), note(D), kind="references"),
        ),
    )
    first = graph.neighbors(note(A), query(direction="out")).value.items
    second = graph.neighbors(note(C), query(direction="out")).value.items
    assert [item.endpoint.id for item in first] == [B]
    assert [item.endpoint.id for item in second] == [D]


def test_insertion_order_does_not_change_results() -> None:
    items = list(chain())
    rng = Random(7)
    rng.shuffle(items)
    first = InMemoryKnowledgeGraph(REV, tuple(items))
    second = InMemoryKnowledgeGraph(REV, tuple(reversed(chain())))
    for endpoint in (note(A), note(B), note(C), note(D)):
        assert (
            first.neighbors(endpoint, query(direction="both")).value
            == second.neighbors(endpoint, query(direction="both")).value
        )


def test_temporal_cutoff_excludes_edges() -> None:
    graph = InMemoryKnowledgeGraph(
        REV,
        (
            relation(
                30,
                note(A),
                note(B),
                temporal=TemporalContext(valid_from="2024-01-01T00:00:00Z", valid_until="2025-01-01T00:00:00Z"),
            ),
            relation(
                31,
                note(A),
                note(C),
                temporal=TemporalContext(
                    observed_at="2020-01-01T00:00:00Z",
                    valid_from="2021-01-01T00:00:00Z",
                    valid_until="2022-01-01T00:00:00Z",
                ),
            ),
        ),
    )
    after = graph.neighbors(note(A), query(as_of="2026-01-01T00:00:00Z"))
    before = graph.neighbors(note(A), query(as_of="2024-06-01T00:00:00Z"))
    observed = graph.neighbors(note(A), query(observed_by="2021-01-01T00:00:00Z"))
    assert after.value.items == ()
    assert [item.endpoint for item in before.value.items] == [note(B)]
    assert [item.endpoint for item in observed.value.items] == [note(C)]
    assert graph.neighbors(note(A), query(observed_by="2019-01-01T00:00:00Z")).value.items == ()


def test_version_condition_matches_exactly_and_versionless_records_remain() -> None:
    graph = InMemoryKnowledgeGraph(
        REV,
        (
            relation(40, note(A), note(B), temporal=TemporalContext(software="knot-base", version="0.1.0")),
            relation(41, note(A), note(C), temporal=TemporalContext(observed_at="2026-12-07T00:00:00Z")),
        ),
    )
    matching = graph.neighbors(note(A), query(software_version=("knot-base", "0.1.0")))
    other = graph.neighbors(note(A), query(software_version=("knot-base", "0.2.0")))
    assert {item.endpoint for item in matching.value.items} == {note(B), note(C)}
    assert {item.endpoint for item in other.value.items} == {note(C)}


def test_claim_endpoints_are_filtered_by_claim_time() -> None:
    claim = Claim(
        id=CLAIM_A,
        note_id=A,
        statement="Measured.",
        origin="human_statement",
        epistemic_status="asserted",
        evidence_ids=(E1,),
        temporal=TemporalContext(valid_from="2024-01-01T00:00:00Z", valid_until="2025-01-01T00:00:00Z"),
        publication=Publication("unreviewed"),
    )
    graph = InMemoryKnowledgeGraph(
        REV,
        (relation(50, ClaimEndpoint("claim", CLAIM_A), note(B), kind="part_of"),),
        claims=(claim,),
    )
    inside = graph.neighbors(ClaimEndpoint("claim", CLAIM_A), query(as_of="2024-06-01T00:00:00Z"))
    outside = graph.neighbors(ClaimEndpoint("claim", CLAIM_A), query(as_of="2026-06-01T00:00:00Z"))
    assert [item.endpoint for item in inside.value.items] == [note(B)]
    assert outside.value.items == ()


def test_two_hop_path_is_explained_in_order() -> None:
    graph = InMemoryKnowledgeGraph(REV, chain())
    result = graph.path(note(A), note(C), query(max_depth=3))
    assert result.value.state == "found"
    assert [step.relation_id.value[-1] for step in result.value.steps] == ["1", "2"]
    assert [step.kind for step in result.value.steps] == ["references", "depends_on"]
    assert result.value.steps[0].source == note(A)
    assert result.value.steps[0].target == note(B)


def test_reverse_direction_has_no_path_without_inbound_edges() -> None:
    graph = InMemoryKnowledgeGraph(REV, chain())
    result = graph.path(note(C), note(A), query(direction="out"))
    assert result.value.state == "no_path"
    assert result.value.steps == ()
    assert result.value.scanned_edges == 1


def test_zero_hop_success_and_unknown_endpoint() -> None:
    graph = InMemoryKnowledgeGraph(REV, chain())
    zero = graph.path(note(A), note(A), query())
    assert zero.value.state == "found"
    assert zero.value.steps == ()
    missing = graph.path(note(A), note(D), query(max_depth=1))
    assert missing.value.state == "budget_exhausted"
    assert missing.value.partial


def test_edge_budget_cutoff_and_exact_cap_success() -> None:
    graph = InMemoryKnowledgeGraph(REV, chain())
    exact = graph.path(note(A), note(C), query(max_depth=3, max_edges=2))
    cut = graph.path(note(A), note(D), query(max_depth=3, max_edges=2))
    assert exact.value.state == "found"
    assert cut.value.state == "budget_exhausted"


def test_exact_edge_cap_with_empty_frontier_is_no_path() -> None:
    graph = InMemoryKnowledgeGraph(REV, (relation(1, note(A), note(B)),))
    result = graph.path(note(A), note(C), query(max_edges=1))
    assert result.value.state == "no_path"
    assert result.value.partial is False
    assert result.value.scanned_edges == 1


def test_exact_edge_cap_with_unconsumed_entry_is_budget_exhausted() -> None:
    graph = InMemoryKnowledgeGraph(REV, (relation(1, note(A), note(B)), relation(2, note(A), note(C))))
    result = graph.path(note(A), note(D), query(max_edges=1))
    assert result.value.state == "budget_exhausted"
    assert result.value.partial is True


def test_node_budget_cutoff() -> None:
    graph = InMemoryKnowledgeGraph(REV, chain())
    result = graph.path(note(A), note(D), query(max_depth=3, max_nodes=2))
    assert result.value.state == "budget_exhausted"
    assert result.value.visited_nodes == 2


def test_incomplete_snapshot_is_explicit() -> None:
    graph = InMemoryKnowledgeGraph(REV, chain(), complete=False)
    result = graph.path(note(C), note(A), query(direction="out"))
    assert result.value.state == "incomplete_snapshot"
    assert result.value.steps == ()


def test_stale_revision_is_refused() -> None:
    graph = InMemoryKnowledgeGraph(REV, chain())
    assert graph.neighbors(note(A), query(at=OTHER_REV)).error.code == "STALE_REVISION"
    assert graph.path(note(A), note(B), query(at=OTHER_REV)).error.code == "STALE_REVISION"


def test_neighbor_output_truncation_is_reported() -> None:
    # Build distinct targets to force the cap without relying on value equality.
    relations = tuple(
        relation(
            100 + index,
            note(A),
            note(NoteId.parse(f"20000000-0000-4000-8000-{index + 500:012d}")),
        )
        for index in range(105)
    )
    graph = InMemoryKnowledgeGraph(REV, relations)
    page = graph.neighbors(note(A), query())
    assert len(page.value.items) == 100
    assert page.value.truncated


def test_storage_neutral_rows_represent_every_relation_kind() -> None:
    kinds: tuple[RelationKind, ...] = (
        "references",
        "supports",
        "contradicts",
        "depends_on",
        "part_of",
        "similar_to",
        "derived_from",
        "supersedes",
    )
    rows = []
    for index, kind in enumerate(kinds):
        source: NoteEndpoint | ClaimEndpoint = note(A)
        target: NoteEndpoint | ClaimEndpoint = note(B)
        if kind in {"supports", "contradicts", "supersedes"}:
            source = ClaimEndpoint("claim", ClaimId.parse(f"10000000-0000-4000-8000-{index + 100:012d}"))
            target = ClaimEndpoint("claim", ClaimId.parse(f"10000000-0000-4000-8000-{index + 200:012d}"))
        item = relation(200 + index, source, target, kind=kind)
        rows.append(
            (
                item.id.value,
                item.source.kind,
                item.source.id.value,
                item.target.kind,
                item.target.id.value,
                item.kind,
                item.status,
            )
        )
    assert len({row[0] for row in rows}) == len(kinds)
    assert {row[5] for row in rows} == set(kinds)


# ---------------------------------------------------------------------------
# Task 6: deterministic entity resolution and inert candidates
# ---------------------------------------------------------------------------


def make_note(note_id: NoteId, title: str, path: str, aliases: tuple[str, ...] = ()) -> Note:
    return Note(
        id=note_id,
        kind="concept",
        title=title,
        path=VaultRelativePath(path),
        snapshot_hash=ContentHash.of_bytes(title.encode()),
        aliases=aliases,
    )


def evidence_item() -> Evidence:
    return Evidence(
        id=E1,
        anchor=SourceAnchor(SourceId("src-fixture"), ContentHash.of_bytes(b"evidence"), ByteSpan(0, 8)),
        excerpt_hash=ContentHash.of_bytes(b"evidence"),
        attribution="Fixture",
        temporal=TemporalContext(observed_at="2026-12-07T00:00:00Z"),
    )


def make_link_context(notes: tuple[Note, ...]) -> tuple[LinkContext, tuple[tuple[VaultRelativePath, NoteId], ...]]:
    entries = []
    documents = []
    parser = ObsidianMarkdownParser()
    for note in notes:
        entries.append(
            InventoryEntry(note.path, "note", 10, ContentHash.of_bytes(note.title.encode()), "text/markdown")
        )
        parsed = parser.parse_document(note.path, f"# {note.title}\n".encode())
        assert isinstance(parsed, Ok)
        documents.append((note.path, parsed.value))
    entries.sort(key=lambda item: item.path.value)
    inventory = VaultInventory(1, tuple(entries), (), None, None, True)

    return build_link_context(inventory, tuple(sorted(documents))), tuple((note.path, note.id) for note in notes)


def make_snapshot(
    notes: tuple[Note, ...],
    relations: tuple[Relation, ...] = (),
    *,
    candidates: frozenset[str] = frozenset(),
    aliases: tuple[EntityAlias, ...] = (),
    claims: tuple[Claim, ...] = (),
    evidence: tuple[Evidence, ...] = (),
    link_context: LinkContext | None = None,
    identity_pairs: tuple[tuple[VaultRelativePath, NoteId], ...] = (),
) -> KnowledgeSnapshot:
    classes = [
        Classification("relation", item.id.value, "candidate" if item.id.value in candidates else "confirmed")
        for item in relations
    ]
    classes.extend(Classification("evidence", item.id.value, "confirmed") for item in evidence)
    return KnowledgeSnapshot(
        revision=ContentHash.of_bytes(b"revision"),
        content_digest=ContentHash.of_bytes(b"revision"),
        notes=notes,
        claims=claims,
        relations=relations,
        evidence=evidence,
        decisions=(),
        sources=(),
        transformations=(),
        events=(),
        trails=(),
        aliases=aliases,
        policies=(),
        classifications=tuple(classes),
        diagnostics=(),
        complete=True,
        link_context=link_context,
        identity_by_path=identity_pairs,
        note_paths=tuple((note.id, note.path) for note in notes),
    )


def test_entity_resolution_by_uuid_title_alias_and_prefix() -> None:
    notes = (
        make_note(A, "Measurement atlas", "A.md", ("Atlas",)),
        make_note(B, "Measurement concept", "B.md"),
        make_note(C, "Reference", "C.md"),
    )
    snapshot = make_snapshot(notes, aliases=(EntityAlias(A, "Atlas"),))
    assert resolve_entity(snapshot, str(A)).state == "resolved"
    assert resolve_entity(snapshot, str(A)).method == "uuid"
    assert resolve_entity(snapshot, "measurement atlas").note_id == A
    assert resolve_entity(snapshot, "atlas").note_id == A
    missing_uuid = NoteId.parse("20000000-0000-4000-8000-000000000099")
    assert resolve_entity(snapshot, str(missing_uuid)).state == "not_found"
    prefix = resolve_entity(snapshot, "meas")
    assert prefix.state == "not_found"
    assert prefix.method == "prefix"
    assert prefix.candidates == (A, B)


def test_entity_resolution_never_selects_between_ties() -> None:
    notes = (
        make_note(A, "Same title", "A.md"),
        make_note(B, "Same title", "B.md"),
    )
    snapshot = make_snapshot(notes)
    result = resolve_entity(snapshot, "same title")
    assert result.state == "ambiguous"
    assert result.candidates == (A, B)


def test_entity_resolution_of_wikilinks_requires_origin() -> None:
    notes = (make_note(A, "Overview", "A.md"), make_note(B, "Concept", "Concept.md"))
    context, identity_pairs = make_link_context(notes)
    snapshot = make_snapshot(notes, link_context=context, identity_pairs=identity_pairs)
    assert resolve_entity(snapshot, "[[Concept]]").state == "not_found"
    resolved = resolve_entity(snapshot, "[[Concept]]", origin_note_id=A)
    assert resolved.state == "resolved"
    assert resolved.note_id == B
    assert resolve_entity(snapshot, "[[Missing]]", origin_note_id=A).state == "not_found"


def test_ambiguous_wikilink_returns_sorted_candidates() -> None:
    notes = (
        make_note(A, "Overview", "A.md"),
        make_note(B, "North shared", "north/Shared.md"),
        make_note(C, "South shared", "south/Shared.md"),
    )
    context, identity_pairs = make_link_context(notes)
    snapshot = make_snapshot(notes, link_context=context, identity_pairs=identity_pairs)
    result = resolve_entity(snapshot, "[[Shared]]", origin_note_id=A)
    assert result.state == "ambiguous"
    assert result.candidates == (B, C)


def test_candidates_are_inert_and_proposals_are_validated() -> None:
    notes = (make_note(A, "A", "A.md"), make_note(B, "B", "B.md"))
    candidate = relation(300, note(A), note(B), kind="similar_to")
    candidate = Relation(
        id=candidate.id,
        source=candidate.source,
        target=candidate.target,
        kind=candidate.kind,
        status="inferred",
        epistemic_status="uncertain",
        evidence_ids=candidate.evidence_ids,
        temporal=candidate.temporal,
        publication=Publication("unreviewed"),
    )
    proposed = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000301"),
        source=note(A),
        target=note(B),
        kind="derived_from",
        status="inferred",
        epistemic_status="uncertain",
        evidence_ids=(E1,),
        temporal=TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        publication=Publication("unreviewed"),
    )
    duplicate = Relation(
        id=proposed.id,
        source=note(A),
        target=note(B),
        kind="derived_from",
        status="inferred",
        epistemic_status="uncertain",
        evidence_ids=(E1,),
        temporal=TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        publication=Publication("unreviewed"),
    )
    snapshot = make_snapshot(
        notes,
        (candidate,),
        candidates=frozenset({candidate.id.value}),
        evidence=(evidence_item(),),
    )
    review = review_candidates(snapshot, note(A), proposals=(proposed, duplicate))
    assert [item.relation.id for item in review.items] == [candidate.id, proposed.id]
    assert [item.relation_id for item in review.refusals] == [proposed.id]
    assert review.refusals[0].code == "duplicate_relation_id"
    assert all(item.relation.status == "inferred" for item in review.items)


def test_candidate_publication_must_be_unreviewed() -> None:
    notes = (make_note(A, "A", "A.md"), make_note(B, "B", "B.md"))
    proposed = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000302"),
        source=note(A),
        target=note(B),
        kind="derived_from",
        status="inferred",
        epistemic_status="uncertain",
        evidence_ids=(E1,),
        temporal=TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        publication=Publication("accepted", DecisionId.parse("50000000-0000-4000-8000-000000000302")),
    )
    review = review_candidates(make_snapshot(notes), note(A), proposals=(proposed,))
    assert review.items == ()
    assert review.refusals[0].code == "candidate_must_be_unreviewed"


def test_candidate_requires_at_least_one_evidence_id() -> None:
    notes = (make_note(A, "A", "A.md"), make_note(B, "B", "B.md"))
    proposed = Relation(
        id=RelationId.parse("40000000-0000-4000-8000-000000000303"),
        source=note(A),
        target=note(B),
        kind="derived_from",
        status="inferred",
        epistemic_status="uncertain",
        evidence_ids=(),
        temporal=TemporalContext(observed_at="2026-12-07T00:00:00Z"),
        publication=Publication("unreviewed"),
    )
    review = review_candidates(make_snapshot(notes), note(A), proposals=(proposed,))
    assert review.items == ()
    assert review.refusals[0].code == "missing_evidence"
