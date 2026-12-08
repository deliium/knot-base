from __future__ import annotations

import dataclasses

from tests.review_support import blob_for, build_fixture, note_effect

from knot_base.application.proposal_review import project_review, select_subset
from knot_base.application.proposal_validation import validate_proposal
from knot_base.domain.identity import NoteId, VaultRelativePath
from knot_base.domain.results import Err, Ok
from knot_base.domain.reviewed_changes import make_operation, review_digest


def _validated():  # type: ignore[no-untyped-def]
    fixture = build_fixture()
    result = validate_proposal(fixture.change(), fixture.session())
    assert isinstance(result, Ok), result
    return result.value


def test_projection_has_exact_diff_and_stable_digest() -> None:
    validated = _validated()
    first = project_review(validated)
    second = project_review(validated)
    assert isinstance(first, Ok) and isinstance(second, Ok)
    projection = first.value
    assert projection.projection_digest == second.value.projection_digest
    assert "-old line" in projection.diff
    assert "+new line" in projection.diff
    assert projection.new_notes == (str(NoteId.parse("22222222-2222-4222-8222-222222222222")),)
    assert any(path == "attachments/file.bin" for path, _hash in projection.assets)
    assert any(ack.startswith("delete:") for ack in projection.acknowledgements)


def test_projection_sanitizes_terminal_control_sequences() -> None:
    fixture = build_fixture()
    note_a = NoteId.parse("11111111-1111-4111-8111-111111111111")
    after = b"---\nid: 11111111-1111-4111-8111-111111111111\n---\n\x1b[31mred\x1b[0m\n"
    blob = blob_for(after)
    operation = make_operation(
        "operator:fixture",
        ordinal=0,
        kind="EDIT",
        artifact="note",
        target=VaultRelativePath("notes/a.md"),
        before=note_effect("notes/a.md", note_a, fixture.files["notes/a.md"]),
        after=note_effect("notes/a.md", note_a, after),
        blob=blob,
        note_id=note_a,
    )
    updated = dataclasses.replace(fixture, operations=(operation,), blobs={str(blob.key): after})
    validated = validate_proposal(updated.change(), updated.session())
    assert isinstance(validated, Ok)
    projection = project_review(validated.value)
    assert isinstance(projection, Ok)
    assert "\x1b" not in projection.value.diff


def test_subset_becomes_a_distinct_revision_without_inherited_approval() -> None:
    validated = _validated()
    change = validated.change
    delete = change.operations[2]
    assert delete.op_id is not None
    subset = select_subset(change, frozenset({delete.op_id.value}))
    assert isinstance(subset, Ok), subset
    assert subset.value.revision_number == change.revision_number + 1
    assert review_digest(subset.value) != review_digest(change)
    assert subset.value.acknowledgements == ()
    assert len(subset.value.operations) == len(change.operations) - 1
    assert all(operation.op_id is not None for operation in subset.value.operations)
    empty = select_subset(
        change, frozenset(operation.op_id.value for operation in change.operations if operation.op_id)
    )
    assert isinstance(empty, Err)
    unknown = select_subset(change, frozenset({"0" * 64}))
    assert isinstance(unknown, Err)
