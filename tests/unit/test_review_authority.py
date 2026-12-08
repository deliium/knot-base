from __future__ import annotations

import re

from tests.review_support import build_fixture

from knot_base.adapters.derived_store import DerivedStore
from knot_base.adapters.review_state import JsonReviewStateStore
from knot_base.adapters.terminal_review import TerminalReviewGateway
from knot_base.application.proposal_review import project_review
from knot_base.application.proposal_validation import validate_proposal
from knot_base.application.review_workflow import (
    build_apply_request,
    load_record,
    mark_validated,
    new_record,
    persist_transition,
    record_approval,
    record_rejection,
    transition,
)
from knot_base.domain.results import Err, Ok


def _projection():  # type: ignore[no-untyped-def]
    fixture = build_fixture()
    validated = validate_proposal(fixture.change(), fixture.session())
    assert isinstance(validated, Ok)
    projection = project_review(validated.value)
    assert isinstance(projection, Ok)
    return validated.value, projection.value


def test_state_machine_requires_validation_and_exact_acknowledgements() -> None:
    validated, projection = _projection()
    record = new_record(validated.change)
    assert record.state == "DRAFT"
    approved = record_approval(
        record,
        projection,
        acknowledged=projection.acknowledgements,
        reviewer="operator",
        challenge="challenge",
    )
    assert isinstance(approved, Err)
    validated_record = mark_validated(validated.change, record)
    assert isinstance(validated_record, Ok)
    missing = record_approval(
        validated_record.value,
        projection,
        acknowledged=(),
        reviewer="operator",
        challenge="challenge",
    )
    assert isinstance(missing, Err)
    approved = record_approval(
        validated_record.value,
        projection,
        acknowledged=projection.acknowledgements,
        reviewer="operator",
        challenge="challenge",
    )
    assert isinstance(approved, Ok)
    assert approved.value.state == "APPROVED"
    request = build_apply_request(
        validated.change,
        projection,
        approved.value,
        challenge="fresh",
        acknowledged=projection.acknowledgements,
    )
    assert isinstance(request, Ok), request
    assert request.value.reviewed_digest == validated.digest
    assert request.value.projection_digest == projection.projection_digest
    assert request.value.reviewed_scope == validated.scope
    replay = build_apply_request(
        validated.change,
        projection,
        approved.value,
        challenge="",
        acknowledged=projection.acknowledgements,
    )
    assert isinstance(replay, Err)
    wrong = build_apply_request(
        validated.change,
        projection,
        approved.value,
        challenge="fresh",
        acknowledged=(),
    )
    assert isinstance(wrong, Err)


def test_terminal_state_is_never_retryable() -> None:
    validated, _projection_value = _projection()
    record = new_record(validated.change)
    validated_record = mark_validated(validated.change, record)
    assert isinstance(validated_record, Ok)
    rejected = record_rejection(validated_record.value, "not this time")
    assert isinstance(rejected, Ok)
    assert isinstance(transition(rejected.value, "APPROVED"), Err)


def test_compare_and_swap_and_audit_history(tmp_path) -> None:  # type: ignore[no-untyped-def]
    validated, projection = _projection()
    store = JsonReviewStateStore(DerivedStore(tmp_path / "state"))
    record = mark_validated(validated.change, new_record(validated.change))
    assert isinstance(record, Ok)
    approved = record_approval(
        record.value,
        projection,
        acknowledged=projection.acknowledgements,
        reviewer="operator",
        challenge="challenge",
    )
    assert isinstance(approved, Ok)
    assert isinstance(persist_transition(store, approved.value, expected_sequence=None), Ok)
    loaded = load_record(store, approved.value.proposal_id)
    assert isinstance(loaded, Ok) and loaded.value == approved.value
    assert isinstance(persist_transition(store, approved.value, expected_sequence=None), Err)
    assert isinstance(persist_transition(store, approved.value, expected_sequence=approved.value.sequence), Ok)
    history = store.history(approved.value.proposal_id)
    assert isinstance(history, Ok)
    assert len(history.value) >= 1


class _ScriptedTerminal:
    def __init__(self, answers: list[str]) -> None:
        self._answers = answers
        self.output: list[str] = []

    def read(self) -> str:
        return self._answers.pop(0)

    def write(self, text: str) -> None:
        self.output.append(text)


def _challenge(output: list[str]) -> str:
    match = re.search(r"challenge: ([0-9a-f]+)", "".join(output))
    assert match is not None
    return match.group(1)


def test_terminal_gateway_requires_exact_challenge_and_each_acknowledgement() -> None:
    _validated, projection = _projection()
    writer = _ScriptedTerminal([])
    gateway = TerminalReviewGateway()
    gateway._write = writer.write  # type: ignore[attr-defined]
    gateway._read_line = lambda: _challenge(writer.output)  # type: ignore[assignment]
    # Each acknowledgement and the final confirmation need a line; feed them through a queue.
    answers = []

    def read_line() -> str:
        if not answers:
            answers.extend([_challenge(writer.output), *(["yes"] * (len(projection.acknowledgements) + 1))])
        return answers.pop(0)

    gateway._read_line = read_line  # type: ignore[assignment]
    result = gateway.confirm(projection, mode="approve")
    assert isinstance(result, Ok), result
    assert result.value.approved is True
    assert set(result.value.acknowledgements) == set(projection.acknowledgements)


def test_terminal_gateway_aborts_without_confirmation() -> None:
    _validated, projection = _projection()
    gateway = TerminalReviewGateway(read_line=lambda: "no", write=lambda _text: None)
    result = gateway.confirm(projection, mode="approve")
    assert isinstance(result, Err)
