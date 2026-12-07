from __future__ import annotations

import pytest

from knot_base.application.retrieval_candidate_hints import (
    build_export,
    export_handle,
    ground_candidate_hints,
)
from knot_base.domain.results import Err, Ok
from knot_base.domain.retrieval_index import ExternalCandidateHint

KEY_A = ("20000000-0000-4000-8000-000000000001", 0, 10)
KEY_B = ("20000000-0000-4000-8000-000000000002", 5, 25)
GEN = "g" * 64


def test_known_handles_are_grounded_and_unknown_ignored() -> None:
    export = build_export(GEN, "r" * 64, ((KEY_A, "alpha"), (KEY_B, "beta")))
    mapping = {export_handle(KEY_A): KEY_A, export_handle(KEY_B): KEY_B}
    hints = (
        ExternalCandidateHint(handle=export_handle(KEY_B), rank=1, score=0.5),
        ExternalCandidateHint(handle="unknown", rank=2),
    )
    outcome = ground_candidate_hints(hints, export, expected_generation=GEN, handle_keys=mapping)
    assert isinstance(outcome, Ok)
    assert [item.key for item in outcome.value] == [KEY_B]


def test_duplicate_ranks_and_stale_generation_are_rejected() -> None:
    export = build_export(GEN, "r" * 64, ((KEY_A, "alpha"),))
    mapping = {export_handle(KEY_A): KEY_A}
    duplicate = (
        ExternalCandidateHint(handle=export_handle(KEY_A), rank=1),
        ExternalCandidateHint(handle=export_handle(KEY_A), rank=1),
    )
    outcome = ground_candidate_hints(duplicate, export, expected_generation=GEN, handle_keys=mapping)
    assert isinstance(outcome, Err)
    stale = ground_candidate_hints(
        (ExternalCandidateHint(handle=export_handle(KEY_A), rank=1),),
        export,
        expected_generation="x" * 64,
        handle_keys=mapping,
    )
    assert isinstance(stale, Err)
    assert stale.error.code == "STALE_REVISION"


def test_nonfinite_scores_and_cap_are_rejected() -> None:
    with pytest.raises(ValueError):
        ExternalCandidateHint(handle="h", rank=1, score=float("nan"))
    export = build_export(GEN, "r" * 64, ((KEY_A, "alpha"),))
    mapping = {export_handle(KEY_A): KEY_A}
    hints = tuple(ExternalCandidateHint(handle="unknown", rank=index + 1) for index in range(101))
    outcome = ground_candidate_hints(hints, export, expected_generation=GEN, handle_keys=mapping)
    assert isinstance(outcome, Err)
