from __future__ import annotations

import dataclasses

from hypothesis import given
from hypothesis import strategies as st
from tests.review_support import build_fixture

from knot_base.application.proposal_validation import validate_proposal
from knot_base.domain.results import Err
from knot_base.domain.reviewed_changes import review_digest


@given(st.binary(min_size=0, max_size=64))
def test_any_unexpected_preimage_bytes_are_refused(content: bytes) -> None:
    fixture = build_fixture()
    files = dict(fixture.files)
    files["notes/a.md"] = content
    drifted = dataclasses.replace(fixture, files=files)
    result = validate_proposal(fixture.change(), drifted.session())
    if content == fixture.files["notes/a.md"]:
        assert not isinstance(result, Err)
    else:
        assert isinstance(result, Err)


@given(st.integers(min_value=0, max_value=2**31))
def test_changed_destination_identity_is_refused(device: int) -> None:
    fixture = build_fixture()
    change = fixture.change()
    if device == change.checkout.device:
        return
    drifted = dataclasses.replace(change, checkout=dataclasses.replace(change.checkout, device=device))
    assert isinstance(validate_proposal(drifted, fixture.session()), Err)


@given(st.text(min_size=0, max_size=32))
def test_acknowledgement_is_part_of_the_review_digest(ack: str) -> None:
    fixture = build_fixture()
    change = fixture.change()
    if not ack:
        return
    changed = dataclasses.replace(change, acknowledgements=(ack,))
    assert review_digest(changed) != review_digest(change)
