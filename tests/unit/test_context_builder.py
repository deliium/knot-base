from __future__ import annotations

from tests.retrieval_support import FIXTURES, knowledge_view

from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.retrieval_snapshot import RetrievalSnapshot
from knot_base.domain.context import ContextBudget, ContextRequest, Utf8ByteEstimateTokenCounter
from knot_base.domain.identity import NoteId
from knot_base.domain.results import Err, Ok
from knot_base.domain.retrieval import RetrievalCandidate
from knot_base.domain.retrieval_index import SearchUnit

CRLF_NOTE = NoteId.parse("33333333-3333-4333-8333-333333333333")


def candidate(view: RetrievalSnapshot, unit: SearchUnit) -> RetrievalCandidate:
    return RetrievalCandidate(
        note_id=unit.note_id,
        note_content_hash=unit.note_hash,
        node_id=unit.node_id,
        span=unit.span,
        result_type=unit.result_type,
        score=1.0,
        rank=1,
        path="lexical",
        origin="canonical_note",
    )


def request_for(
    view: RetrievalSnapshot,
    candidates: tuple[RetrievalCandidate, ...],
    *,
    tokens: int = 512,
) -> ContextRequest:
    return ContextRequest(
        query="atlas",
        at=view.revision,
        level="L1_STRUCTURAL",
        candidates=candidates,
        budget=ContextBudget(
            max_tokens=tokens,
            max_bytes=16 * 1024,
            max_characters=16 * 1024,
            tokenizer=Utf8ByteEstimateTokenCounter(),
        ),
    )


class FixedCounter:
    def __init__(self, value: object) -> None:
        self._value = value

    @property
    def name(self) -> str:
        return "fixed-test-counter"

    def count(self, text: str) -> int:
        return self._value  # type: ignore[return-value]


def test_crlf_and_multibyte_slices_decode_exactly() -> None:
    view = knowledge_view(FIXTURES / "rich-vault")
    raw = view.raw(CRLF_NOTE)
    assert raw is not None
    units = [unit for unit in view.units if unit.note_id == CRLF_NOTE and unit.result_type == "block"]
    assert units
    selection = BudgetedContextBuilder(view).build_checked(
        request_for(view, tuple(candidate(view, unit) for unit in units)), view
    )
    assert isinstance(selection, Ok), selection
    assert selection.value.bundle.segments
    for segment, record in zip(selection.value.bundle.segments, selection.value.records, strict=True):
        assert "\ufffd" not in segment.text
        if record.reason == "ancestor_heading":
            continue
        assert segment.text == raw[segment.span.start_byte : segment.span.end_byte].decode("utf-8")


def test_invalid_tokenizer_results_abstain_as_unavailable() -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    unit = next(unit for unit in view.units if unit.result_type == "block")
    for value in (True, -1, 1.5):
        request = ContextRequest(
            query="atlas",
            at=view.revision,
            level="L1_STRUCTURAL",
            candidates=(candidate(view, unit),),
            budget=ContextBudget(
                max_tokens=64,
                max_bytes=4096,
                max_characters=4096,
                tokenizer=FixedCounter(value),
            ),
        )
        outcome = BudgetedContextBuilder(view).build_checked(request, view)
        assert isinstance(outcome, Err), value
        assert outcome.error.code == "UNAVAILABLE"


def test_opaque_blocks_are_never_partially_rendered() -> None:
    view = knowledge_view(FIXTURES / "rich-vault")
    unit = next(unit for unit in view.units if unit.block_kind == "code" and unit.result_type == "block")
    raw = view.raw(unit.note_id)
    assert raw is not None
    full = raw[unit.span.start_byte : unit.span.end_byte].decode("utf-8")
    request = ContextRequest(
        query="mermaid",
        at=view.revision,
        level="L1_STRUCTURAL",
        candidates=(candidate(view, unit),),
        budget=ContextBudget(
            max_tokens=2,
            max_bytes=8,
            max_characters=8,
            tokenizer=Utf8ByteEstimateTokenCounter(),
        ),
    )
    outcome = BudgetedContextBuilder(view).build_checked(request, view)
    assert isinstance(outcome, Ok), outcome
    for segment in outcome.value.bundle.segments:
        if segment.node_id == unit.node_id:
            assert segment.text == full
            assert (segment.span.start_byte, segment.span.end_byte) == (unit.span.start_byte, unit.span.end_byte)


def test_duplicate_candidates_do_not_duplicate_rendered_text() -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    unit = next(unit for unit in view.units if unit.result_type == "block")
    duplicated = candidate(view, unit)
    outcome = BudgetedContextBuilder(view).build_checked(
        request_for(view, (duplicated, duplicated)),
        view,
    )
    assert isinstance(outcome, Ok), outcome
    assert sum(1 for segment in outcome.value.bundle.segments if segment.node_id == unit.node_id) == 1
    assert outcome.value.rendered.count(outcome.value.bundle.segments[0].text) == 1


def test_foreign_revision_is_rejected_before_rendering() -> None:
    view = knowledge_view(FIXTURES / "knowledge-vault")
    from knot_base.domain.identity import Revision

    request = ContextRequest(
        query="atlas",
        at=Revision("0" * 64),
        level="L1_STRUCTURAL",
        candidates=(),
        budget=ContextBudget(
            max_tokens=8,
            max_bytes=1024,
            max_characters=1024,
            tokenizer=Utf8ByteEstimateTokenCounter(),
        ),
    )
    outcome = BudgetedContextBuilder(view).build_checked(request, view)
    assert isinstance(outcome, Err)
    assert outcome.error.code == "STALE_REVISION"
