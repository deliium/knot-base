from __future__ import annotations

import pytest

from knot_base.domain.context import (
    CodepointTokenCounter,
    ContextBudget,
    ContextBundle,
    ContextExpansionPolicy,
    ContextRequest,
    ContextSegment,
    deduplicate_segments,
    evidence_priority,
    spans_overlap,
)
from knot_base.domain.identity import ContentHash, NoteId, Revision, StructuralNodeId
from knot_base.domain.retrieval import RetrievalCandidate
from knot_base.domain.structure import SourceSpan

NOTE = NoteId.parse("65f2f872-b9f1-4e31-81d1-51328562b089")
HASH = ContentHash.of_bytes(b"note")
REVISION = Revision("revision-1")


def budget(**overrides: object) -> ContextBudget:
    values: dict[str, object] = {
        "max_tokens": 100,
        "max_bytes": 1000,
        "max_characters": 1000,
    }
    values.update(overrides)
    return ContextBudget(**values)  # type: ignore[arg-type]


def segment(start: int, end: int, *, origin: str = "canonical_note", text: str = "text") -> ContextSegment:
    return ContextSegment(
        note_id=NOTE,
        node_id=StructuralNodeId(f"node-{start}-{end}"),
        span=SourceSpan(start, end, 1, 1, start, end),
        text=text,
        origin=origin,  # type: ignore[arg-type]
    )


def candidate() -> RetrievalCandidate:
    return RetrievalCandidate(
        note_id=NOTE,
        note_content_hash=HASH,
        node_id=StructuralNodeId("node-1"),
        span=SourceSpan(0, 4, 1, 1, 0, 4),
        result_type="block",
        score=1.0,
        rank=1,
        path="structural",
        origin="canonical_note",
    )


def test_context_budget_is_strict_and_has_a_codepoint_fallback() -> None:
    value = budget(reserve_tokens=10)
    assert value.available_tokens == 90
    assert value.tokenizer.name == "codepoint-fallback-v1"
    assert value.measure("café") == (4, 5, 4)
    assert isinstance(value.tokenizer, CodepointTokenCounter)
    for overrides in (
        {"max_tokens": 0},
        {"max_bytes": 0},
        {"max_characters": 0},
        {"reserve_tokens": -1},
        {"reserve_tokens": 100},
    ):
        with pytest.raises(ValueError):
            budget(**overrides)


def test_expansion_policy_bounds_structural_and_graph_work() -> None:
    policy = ContextExpansionPolicy()
    assert policy.include_parent and policy.include_children
    assert not policy.include_siblings
    with pytest.raises(ValueError):
        ContextExpansionPolicy(max_structural_depth=-1)
    with pytest.raises(ValueError):
        ContextExpansionPolicy(max_structural_depth=17)
    with pytest.raises(ValueError):
        ContextExpansionPolicy(max_graph_depth=-1)
    with pytest.raises(ValueError):
        ContextExpansionPolicy(max_graph_candidates=-1)
    with pytest.raises(ValueError):
        ContextExpansionPolicy(allowed_relations=frozenset({""}))


def test_original_evidence_outranks_synthetic_summaries() -> None:
    assert evidence_priority("canonical_note") < evidence_priority("synthetic_summary")
    assert evidence_priority("source_original") < evidence_priority("derived_index")
    with pytest.raises(ValueError):
        evidence_priority("unknown")


def test_overlapping_parent_and_child_spans_are_deduplicated() -> None:
    parent = segment(0, 10)
    child = segment(2, 5)
    synthetic = segment(1, 9, origin="synthetic_summary")
    assert spans_overlap(parent.span, child.span)
    kept = deduplicate_segments((synthetic, child, parent))
    assert kept == (parent,)


def test_context_bundle_cannot_exceed_its_budget_or_abstain_silently() -> None:
    value = budget(max_tokens=10, max_bytes=10, max_characters=10)
    with pytest.raises(ValueError):
        ContextBundle(
            schema_version=1,
            budget=value,
            segments=(segment(0, 4),),
            used_tokens=11,
            used_bytes=4,
            used_characters=4,
        )
    with pytest.raises(ValueError):
        ContextBundle(
            schema_version=1,
            budget=value,
            segments=(),
            used_tokens=0,
            used_bytes=0,
            used_characters=0,
        )
    with pytest.raises(ValueError):
        ContextBundle(
            schema_version=1,
            budget=value,
            segments=(),
            used_tokens=0,
            used_bytes=0,
            used_characters=0,
            abstained=True,
        )
    abstained = ContextBundle(
        schema_version=1,
        budget=value,
        segments=(),
        used_tokens=0,
        used_bytes=0,
        used_characters=0,
        abstained=True,
        diagnostics=("NO_EVIDENCE",),
    )
    assert abstained.abstained is True


def test_context_request_requires_grounded_candidates_and_a_valid_level() -> None:
    request = ContextRequest(
        query="atlas",
        at=REVISION,
        level="L0_DIRECT",
        candidates=(candidate(),),
        budget=budget(),
    )
    assert request.policy.include_parent is True
    with pytest.raises(ValueError):
        ContextRequest(query=" ", at=REVISION, level="L0_DIRECT", candidates=(), budget=budget())
    with pytest.raises(ValueError):
        ContextRequest(
            query="atlas",
            at=REVISION,
            level="L9_UNKNOWN",  # type: ignore[arg-type]
            candidates=(),
            budget=budget(),
        )
