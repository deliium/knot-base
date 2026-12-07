from __future__ import annotations

from tests.compiler_support import (
    CONCEPT_ID,
    EmptySearch,
    FailingSearch,
    snapshot_for,
    view_for,
)

from knot_base.application.compiler_decisions import decide_topics
from knot_base.application.compiler_retrieval import gather_grounded_topics, topic_groups
from knot_base.domain.compilation import (
    CompilationLimits,
    ConfidenceBasis,
    GroundedStatus,
    GroundedTopic,
    Suggestion,
    TopicGroup,
)
from knot_base.domain.retrieval_index import VerifiedCitation
from knot_base.domain.structure import SourceSpan


def citation(note_id: object) -> VerifiedCitation:
    view = view_for()
    meta = next(item for item in view.notes if item.note_id == note_id)
    return VerifiedCitation(
        note_id=meta.note_id,
        note_hash=meta.raw_hash,
        path=meta.path,
        node_id=__import__("knot_base.domain.identity", fromlist=["StructuralNodeId"]).StructuralNodeId("node-1"),
        span=SourceSpan(0, 1, 1, 1, 0, 1),
        heading_path=(meta.title,),
        result_type="section",
        origin="canonical_note",
    )


def group(snapshot: object, heading: str) -> TopicGroup:
    return next(item for item in topic_groups(snapshot) if item.heading_path and item.heading_path[-1] == heading)


def grounded(
    snapshot: object,
    heading: str,
    *,
    status: GroundedStatus,
    confidence: ConfidenceBasis,
    citations: tuple[VerifiedCitation, ...] = (),
    self_hits: int = 0,
    diagnostics: tuple[str, ...] = (),
) -> GroundedTopic:
    return GroundedTopic(
        group=group(snapshot, heading),
        query=heading,
        revision=snapshot.revision,
        generation="g",
        citations=citations,
        self_hits=self_hits,
        status=status,
        confidence=confidence,
        diagnostics=diagnostics,
    )


def test_empty_successful_search_allows_standalone_create_but_not_preamble() -> None:
    snapshot = snapshot_for()
    grounded_topics = gather_grounded_topics(snapshot, EmptySearch(snapshot.revision, "g"), CompilationLimits())  # type: ignore[arg-type]
    assert grounded_topics.value is not None  # type: ignore[union-attr]
    decisions = decide_topics(snapshot, grounded_topics.value)  # type: ignore[union-attr]
    assert any(item.action == "CREATE" for item in decisions)
    assert any(item.action == "SKIP" and item.reason == "preamble_stays_in_overview" for item in decisions)
    assert len([item for item in decisions if item.action == "CREATE"]) <= 8


def test_grounded_existing_note_prefers_enrichment() -> None:
    snapshot = snapshot_for()
    topic = grounded(
        snapshot,
        "Comparison tables",
        status="grounded",
        confidence="grounded_hit",
        citations=(citation(CONCEPT_ID),),
    )
    decisions = decide_topics(snapshot, (topic,))
    assert decisions[0].action == "ENRICH"
    assert decisions[0].target_note_id == CONCEPT_ID


def test_ambiguous_alias_without_target_skips() -> None:
    snapshot = snapshot_for()
    topic = grounded(
        snapshot,
        "Comparison tables",
        status="empty",
        confidence="exact_alias",
    )
    decisions = decide_topics(snapshot, (topic,))
    assert decisions[0].action == "SKIP"
    assert decisions[0].reason == "ambiguous_duplicate_title"


def test_partial_lookup_is_not_proof_of_novelty() -> None:
    snapshot = snapshot_for()
    topic = grounded(
        snapshot,
        "Method",
        status="partial",
        confidence="unresolved",
        self_hits=1,
    )
    decisions = decide_topics(snapshot, (topic,))
    assert decisions[0].action == "SKIP"
    assert decisions[0].reason == "duplicate_check_incomplete"


def test_dated_conflict_requests_explicit_reconciliation() -> None:
    snapshot = snapshot_for()
    topic = grounded(
        snapshot,
        "References",
        status="empty",
        confidence="unresolved",
    )
    decisions = decide_topics(snapshot, (topic,))
    assert decisions[0].action == "RECONCILE"
    assert decisions[0].comparator == "temporal"


def test_failed_retrieval_blocks_decisions_without_fabricating_actions() -> None:
    snapshot = snapshot_for()
    result = gather_grounded_topics(snapshot, FailingSearch(), CompilationLimits())  # type: ignore[arg-type]
    assert result.value is not None  # type: ignore[union-attr]
    topics = result.value  # type: ignore[assignment]
    assert all(topic.status == "unavailable" for topic in topics)
    decisions = decide_topics(snapshot, topics)
    assert all(item.action == "SKIP" for item in decisions)


def test_inference_suggestion_cannot_override_stale_evidence() -> None:
    snapshot = snapshot_for()
    topic = grounded(
        snapshot,
        "Comparison tables",
        status="stale",
        confidence="unresolved",
        diagnostics=("STALE_REVISION",),
    )
    suggestion = Suggestion(kind="action", topic_key=topic.group.key, action="CREATE")
    decisions = decide_topics(snapshot, (topic,), (suggestion,))
    assert decisions[0].action == "SKIP"
    assert decisions[0].reason == "stale_evidence"
    assert decisions[0].origin == "original_evidence"


def test_inference_suggestion_cannot_exceed_new_note_budget() -> None:
    snapshot = snapshot_for()
    first = grounded(snapshot, "Comparison tables", status="empty", confidence="unresolved")
    second = grounded(snapshot, "Method", status="empty", confidence="unresolved")
    suggestion = Suggestion(kind="action", topic_key=second.group.key, action="CREATE")
    decisions = decide_topics(
        snapshot,
        (first, second),
        (suggestion,),
        CompilationLimits(max_new_notes=1),
    )
    assert [item.action for item in decisions] == ["CREATE", "SKIP"]
    assert decisions[1].reason == "new_note_budget_exhausted"


def test_inference_suggestion_requires_a_unique_enrich_target() -> None:
    snapshot = snapshot_for()
    topic = grounded(snapshot, "Comparison tables", status="empty", confidence="exact_alias")
    suggestion = Suggestion(kind="action", topic_key=topic.group.key, action="ENRICH")
    decisions = decide_topics(snapshot, (topic,), (suggestion,))
    assert decisions[0].action == "SKIP"
    assert decisions[0].reason == "ambiguous_duplicate_title"


def test_no_standalone_value_skips_single_paragraph() -> None:
    snapshot = snapshot_for()
    topics = topic_groups(snapshot)
    small = next(
        topic for topic in topics if topic.heading_path and topic.heading_path[-1] == "Prompt-injection sample"
    )
    topic = GroundedTopic(
        group=small,
        query="x",
        revision=snapshot.revision,
        generation="g",
        status="empty",
        confidence="unresolved",
    )
    decisions = decide_topics(snapshot, (topic,))
    assert decisions[0].action == "SKIP"
    assert decisions[0].reason == "no_standalone_value"
