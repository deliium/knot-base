from __future__ import annotations

import pytest

from knot_base.domain.identity import ContentHash, NoteId, Revision, SourceId, StructuralNodeId
from knot_base.domain.records import ByteSpan, EvidenceRef
from knot_base.domain.results import Err, Ok
from knot_base.domain.retrieval import (
    AdaptiveRetrievalPolicy,
    RetrievalCandidate,
    RetrievalCapabilities,
    RetrievalRequest,
    RetrievalResult,
    level_requires_llm,
    level_requires_semantic_index,
)
from knot_base.domain.structure import SourceSpan

NOTE = NoteId.parse("65f2f872-b9f1-4e31-81d1-51328562b089")
HASH = ContentHash.of_bytes(b"note")
NODE = StructuralNodeId("derived-node-1")
SPAN = SourceSpan(0, 4, 1, 1, 0, 4)
REVISION = Revision("revision-1")


def candidate(**overrides: object) -> RetrievalCandidate:
    values: dict[str, object] = {
        "note_id": NOTE,
        "note_content_hash": HASH,
        "node_id": NODE,
        "span": SPAN,
        "result_type": "block",
        "score": 0.5,
        "rank": 1,
        "path": "structural",
        "origin": "canonical_note",
    }
    values.update(overrides)
    return RetrievalCandidate(**values)  # type: ignore[arg-type]


def result(**overrides: object) -> RetrievalResult:
    values: dict[str, object] = {
        "schema_version": 1,
        "query": "atlas measurements",
        "at": REVISION,
        "level": "L1_STRUCTURAL",
        "candidates": (candidate(),),
    }
    values.update(overrides)
    return RetrievalResult(**values)  # type: ignore[arg-type]


def test_l0_and_l1_do_not_require_an_llm() -> None:
    assert not level_requires_llm("L0_DIRECT")
    assert not level_requires_llm("L1_STRUCTURAL")
    assert level_requires_llm("L2_REASONING")
    assert level_requires_llm("L3_DEEP")
    assert not level_requires_semantic_index("L2_REASONING")
    assert level_requires_semantic_index("L3_DEEP")


def test_default_policy_stays_at_l1_and_gates_optional_levels() -> None:
    policy = AdaptiveRetrievalPolicy()
    capabilities = RetrievalCapabilities()
    escalated = policy.escalate("L1_STRUCTURAL", "L2_REASONING", capabilities)
    assert isinstance(escalated, Err)
    assert escalated.error.code == "UNAVAILABLE"


def test_l2_requires_explicit_llm_opt_in_and_available_model() -> None:
    policy = AdaptiveRetrievalPolicy(max_level="L2_REASONING", allow_llm=False)
    denied = policy.escalate("L1_STRUCTURAL", "L2_REASONING", RetrievalCapabilities(llm_available=True))
    assert isinstance(denied, Err)
    assert denied.error.code == "UNAVAILABLE"

    enabled = AdaptiveRetrievalPolicy(max_level="L2_REASONING", allow_llm=True)
    allowed = enabled.escalate("L1_STRUCTURAL", "L2_REASONING", RetrievalCapabilities(llm_available=True))
    assert isinstance(allowed, Ok)
    assert allowed.value == "L2_REASONING"


def test_l3_requires_a_semantic_index_and_is_bounded_by_max_level() -> None:
    policy = AdaptiveRetrievalPolicy(max_level="L3_DEEP", allow_llm=True)
    without_semantic = policy.escalate(
        "L2_REASONING",
        "L3_DEEP",
        RetrievalCapabilities(llm_available=True, semantic_index_available=False),
    )
    assert isinstance(without_semantic, Err)
    assert without_semantic.error.code == "UNAVAILABLE"

    bounded = AdaptiveRetrievalPolicy(
        max_level="L2_REASONING",
        allow_llm=True,
    )
    beyond = bounded.escalate(
        "L2_REASONING",
        "L3_DEEP",
        RetrievalCapabilities(llm_available=True, semantic_index_available=True),
    )
    assert isinstance(beyond, Err)
    assert beyond.error.code == "UNAVAILABLE"


def test_escalation_is_single_step_and_never_downgrades() -> None:
    policy = AdaptiveRetrievalPolicy(max_level="L3_DEEP", allow_llm=True)
    skipped = policy.escalate("L0_DIRECT", "L2_REASONING", RetrievalCapabilities(llm_available=True))
    assert isinstance(skipped, Err)
    assert skipped.error.code == "POLICY_DENIED"
    downgrade = policy.escalate("L1_STRUCTURAL", "L0_DIRECT", RetrievalCapabilities())
    assert isinstance(downgrade, Err)
    assert downgrade.error.code == "INVALID_ARGUMENT"


def test_candidate_requires_grounding_and_finite_scores() -> None:
    with pytest.raises(ValueError):
        candidate(origin="source_original")
    with pytest.raises(ValueError):
        candidate(score=float("nan"))
    with pytest.raises(ValueError):
        candidate(rank=-1)
    original = candidate(
        origin="source_original",
        evidence=EvidenceRef(SourceId("source-1"), ContentHash.of_bytes(b"source"), ByteSpan(0, 4)),
    )
    assert original.is_synthetic is False
    assert candidate(origin="synthetic_summary").is_synthetic is True


def test_empty_retrieval_must_abstain_with_diagnostics() -> None:
    with pytest.raises(ValueError):
        result(candidates=())
    with pytest.raises(ValueError):
        result(candidates=(), abstained=True)
    abstained = result(candidates=(), abstained=True, diagnostics=("NO_EVIDENCE",))
    assert abstained.abstained is True
    with pytest.raises(ValueError):
        result(abstained=True, diagnostics=("NO_EVIDENCE",))


def test_candidates_must_be_ranked_uniquely_and_in_order() -> None:
    with pytest.raises(ValueError):
        result(candidates=(candidate(rank=2), candidate(rank=1)))
    with pytest.raises(ValueError):
        result(candidates=(candidate(rank=1), candidate(rank=1)))


def test_retrieval_request_validates_query_and_bounds() -> None:
    request = RetrievalRequest(query="atlas", limit=5, at=REVISION)
    assert request.level == "L1_STRUCTURAL"
    with pytest.raises(ValueError):
        RetrievalRequest(query=" ", limit=5, at=REVISION)
    with pytest.raises(ValueError):
        RetrievalRequest(query="atlas", limit=0, at=REVISION)
