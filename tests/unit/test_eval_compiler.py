from __future__ import annotations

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
TABLE_HASH = "1" * 64
IMAGE_HASH = "2" * 64


def _judgment(*, allowed_duplicates: int = 0) -> CompilerJudgmentV1:
    return CompilerJudgmentV1(
        case_id="case-1",
        note_id=NOTE,
        source_sha256="0" * 64,
        expected_actions=("ENRICH",),
        required_slices=(
            RequiredSlice("table", NOTE, TABLE_HASH, 0, 10),
            RequiredSlice("image", NOTE, IMAGE_HASH, 10, 20),
        ),
        protected_literals=(ProtectedLiteral("1,024.75", "ops/s", "v1"),),
        expected_relations=((NOTE, NOTE, "references"),),
        allowed_duplicates=allowed_duplicates,
    )


def _observation(
    *,
    table_disposition: str = "active",
    table_hash: str = TABLE_HASH,
    image_disposition: str = "active",
    image_hash: str = IMAGE_HASH,
    actions: tuple[str, ...] = ("ENRICH",),
    text: bytes = b"| Beta | 1,024.75 ops/s |",
    relations: tuple[tuple[str, str, str], ...] = ((NOTE, NOTE, "references"),),
    duplicates: int = 0,
    unsupported: int = 0,
    review_edits: int = 0,
    integrated_sources: int = 1,
    elapsed_ms: int = 0,
) -> CompilerObservationV1:
    return CompilerObservationV1(
        case_id="case-1",
        snapshot_digest="3" * 64,
        actions=actions,
        elements=(
            ObservedElement("table", NOTE, table_hash, table_disposition),
            ObservedElement("image", NOTE, image_hash, image_disposition),
        ),
        text_by_note=((NOTE, text),),
        relations=relations,
        introduced_duplicates=duplicates,
        unsupported_claims=unsupported,
        human_review_edits=review_edits,
        integrated_sources=integrated_sources,
        elapsed_ms=elapsed_ms,
    )


def test_clean_observation_passes() -> None:
    report = score_compiler(_judgment(), _observation())
    assert isinstance(report, Ok)
    value = report.value
    assert value.outcome == "pass"
    assert value.table_retained and value.image_retained
    assert value.retained == 2
    assert value.action_match


def test_corrupt_table_bytes_fail_without_retention_credit() -> None:
    report = score_compiler(_judgment(), _observation(table_hash="4" * 64))
    assert isinstance(report, Ok)
    assert report.value.outcome == "fail"
    assert report.value.corrupt == 1
    assert report.value.table_retained is False
    assert report.value.retained == 1


def test_missing_image_and_unresolved_attachment_are_distinct() -> None:
    missing = score_compiler(
        _judgment(),
        CompilerObservationV1(
            case_id="case-1",
            snapshot_digest="3" * 64,
            actions=("ENRICH",),
            elements=(ObservedElement("table", NOTE, TABLE_HASH, "active"),),
            text_by_note=((NOTE, b"| Beta | 1,024.75 ops/s |"),),
            relations=((NOTE, NOTE, "references"),),
        ),
    )
    assert isinstance(missing, Ok)
    assert missing.value.missing == 1
    assert missing.value.image_retained is False

    unresolved = score_compiler(
        _judgment(),
        _observation(image_disposition="unresolved"),
    )
    assert isinstance(unresolved, Ok)
    assert unresolved.value.unresolved_attachment == 1
    assert unresolved.value.outcome == "fail"


def test_falsified_literal_action_mismatch_duplicates_and_false_links_fail() -> None:
    falsified = score_compiler(_judgment(), _observation(text=b"| Beta | 999.00 ops/s |"))
    assert isinstance(falsified, Ok)
    assert falsified.value.falsified_literals == 1

    wrong_action = score_compiler(_judgment(), _observation(actions=("SKIP",)))
    assert isinstance(wrong_action, Ok)
    assert wrong_action.value.action_match is False

    duplicated = score_compiler(_judgment(), _observation(duplicates=1))
    assert isinstance(duplicated, Ok)
    assert duplicated.value.outcome == "fail"

    false_link = score_compiler(
        _judgment(),
        _observation(relations=((NOTE, NOTE, "contradicts"),)),
    )
    assert isinstance(false_link, Ok)
    assert false_link.value.false_links == 1
    assert false_link.value.relation_precision.value == 0.0


def test_archived_original_counts_as_retained_but_not_active() -> None:
    report = score_compiler(_judgment(), _observation(table_disposition="retained_archive"))
    assert isinstance(report, Ok)
    assert report.value.archived == 1
    assert report.value.retained == 2
    assert report.value.table_retained


def test_unsupported_claim_blocks_pass() -> None:
    report = score_compiler(_judgment(), _observation(unsupported=1))
    assert isinstance(report, Ok)
    assert report.value.outcome == "fail"
    assert report.value.unsupported_claims == 1


def test_case_identity_mismatch_is_rejected() -> None:
    other = CompilerObservationV1(
        case_id="case-2",
        snapshot_digest="3" * 64,
        actions=("ENRICH",),
        elements=(),
    )
    report = score_compiler(_judgment(), other)
    assert not isinstance(report, Ok)
    assert report.error.code == "INVALID_ARGUMENT"


def test_relation_entity_precision_and_integration_cost_are_reported() -> None:
    report = score_compiler(
        _judgment(),
        _observation(relations=((NOTE, NOTE, "references"),), review_edits=2, integrated_sources=2, elapsed_ms=40),
    )
    assert isinstance(report, Ok)
    value = report.value
    assert value.relation_precision.value == 1.0
    assert value.relation_recall.value == 1.0
    assert value.entity_precision.value == 1.0
    assert value.entity_recall.value == 1.0
    assert value.post_review_edits == 2
    assert value.cost_per_integrated_source_ms.value == 20.0

    false_link = score_compiler(
        _judgment(),
        _observation(relations=((NOTE, NOTE, "references"), (NOTE, NOTE, "cites"))),
    )
    assert isinstance(false_link, Ok)
    assert false_link.value.false_links == 1
    assert false_link.value.relation_precision.value == 0.5
    assert false_link.value.relation_recall.value == 1.0
