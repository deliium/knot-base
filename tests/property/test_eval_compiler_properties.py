from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from knot_base.application.eval_compiler import score_compiler
from knot_base.domain.evaluation import (
    CompilerJudgmentV1,
    CompilerObservationV1,
    ObservedElement,
    ProtectedLiteral,
    RequiredSlice,
)
from knot_base.domain.results import Ok

NOTE = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def _judgment(hash_value: str) -> CompilerJudgmentV1:
    return CompilerJudgmentV1(
        case_id="case-1",
        note_id=NOTE,
        source_sha256="0" * 64,
        expected_actions=("ENRICH",),
        required_slices=(RequiredSlice("table", NOTE, hash_value, 0, 10),),
        protected_literals=(ProtectedLiteral("42", "units", "v1"),),
        expected_relations=(),
    )


def _observation(hash_value: str, text: bytes, duplicate: bool = False) -> CompilerObservationV1:
    return CompilerObservationV1(
        case_id="case-1",
        snapshot_digest="3" * 64,
        actions=("ENRICH",),
        elements=(ObservedElement("table", NOTE, hash_value, "active"),),
        text_by_note=((NOTE, text),),
        introduced_duplicates=1 if duplicate else 0,
    )


@settings(max_examples=30, deadline=None)
@given(st.text(alphabet="0123456789abcdef", min_size=64, max_size=64))
def test_only_exact_hash_earns_retention(hash_value: str) -> None:
    report = score_compiler(_judgment(hash_value), _observation(hash_value, b"42 units"))
    assert isinstance(report, Ok)
    assert report.value.retained == 1
    assert report.value.outcome == "pass"


@settings(max_examples=30, deadline=None)
@given(
    st.text(alphabet="0123456789abcdef", min_size=64, max_size=64),
    st.text(alphabet="0123456789abcdef", min_size=64, max_size=64),
)
def test_synthetic_rehash_never_earns_credit(first: str, second: str) -> None:
    report = score_compiler(_judgment(first), _observation(second, b"42 units"))
    assert isinstance(report, Ok)
    if first == second:
        assert report.value.retained == 1
    else:
        assert report.value.retained == 0
        assert report.value.outcome == "fail"


@settings(max_examples=20, deadline=None)
@given(st.booleans())
def test_duplicate_flag_is_deterministic(duplicate: bool) -> None:
    report = score_compiler(_judgment("1" * 64), _observation("1" * 64, b"42 units", duplicate))
    assert isinstance(report, Ok)
    assert report.value.duplicates_introduced == int(duplicate)
    assert (report.value.outcome == "pass") != duplicate
