"""Pure compiler-fidelity scoring over independently labelled case observations.

The scorer never calls the compiler, a provider or a writer. It compares exact bytes and
explicit dispositions so summary text cannot earn retention credit.
"""

from __future__ import annotations

from collections import Counter

from knot_base.domain.evaluation import (
    CompilerJudgmentV1,
    CompilerObservationV1,
    CompilerScoreReport,
    MetricResult,
    RequiredSlice,
)
from knot_base.domain.results import Result, err, ok


def _ratio(numerator: float, denominator: float) -> MetricResult:
    if denominator <= 0:
        return MetricResult(None, numerator, denominator, "null_denominator")
    return MetricResult(numerator / denominator, numerator, denominator, "ok")


def _find_retained(
    judgment: CompilerJudgmentV1,
    observation: CompilerObservationV1,
    required: RequiredSlice,
) -> str:
    same_identity = [
        element
        for element in observation.elements
        if element.kind == required.kind and element.note_id == required.note_id
    ]
    for element in same_identity:
        if element.disposition in {"active", "relocated", "retained_archive"} and (
            element.content_sha256 == required.content_sha256
        ):
            return element.disposition
        if element.disposition == "unresolved":
            return "unresolved"
    if same_identity:
        return "corrupt"
    return "missing"


def score_compiler(
    judgment: CompilerJudgmentV1,
    observation: CompilerObservationV1,
) -> Result[CompilerScoreReport]:
    if judgment.case_id != observation.case_id:
        return err("INVALID_ARGUMENT")

    retained = relocated = archived = missing = corrupt = unresolved = 0
    table_required = table_retained_count = 0
    image_required = image_retained_count = 0
    for required in judgment.required_slices:
        state = _find_retained(judgment, observation, required)
        if state == "active":
            retained += 1
        elif state == "relocated":
            relocated += 1
            retained += 1
        elif state == "retained_archive":
            archived += 1
            retained += 1
        elif state == "unresolved":
            unresolved += 1
        elif state == "corrupt":
            corrupt += 1
        else:
            missing += 1
        if required.kind == "table":
            table_required += 1
            table_retained_count += int(state in {"active", "relocated", "retained_archive"})
        if required.kind == "image":
            image_required += 1
            image_retained_count += int(state in {"active", "relocated", "retained_archive"})

    text = b"".join(payload for _note_id, payload in observation.text_by_note)
    falsified = sum(1 for literal in judgment.protected_literals if literal.value.encode("utf-8") not in text)

    expected_relations = set(judgment.expected_relations)
    observed_relations = set(observation.relations)
    matched_relations = expected_relations & observed_relations
    false_links = len(observed_relations - expected_relations)
    relation_precision = _ratio(len(matched_relations), len(observed_relations))
    relation_recall = _ratio(len(matched_relations), len(expected_relations))
    expected_entities = {endpoint for source, target, _kind in expected_relations for endpoint in (source, target)}
    observed_entities = {endpoint for source, target, _kind in observed_relations for endpoint in (source, target)}
    matched_entities = expected_entities & observed_entities
    entity_precision = _ratio(len(matched_entities), len(observed_entities))
    entity_recall = _ratio(len(matched_entities), len(expected_entities))
    cost_per_integrated_source = _ratio(float(observation.elapsed_ms), float(observation.integrated_sources))

    action_matrix = dict(Counter(observation.actions))
    action_match = set(judgment.expected_actions) == set(observation.actions)
    duplicates_ok = observation.introduced_duplicates <= judgment.allowed_duplicates
    clean = (
        missing == 0
        and corrupt == 0
        and unresolved == 0
        and falsified == 0
        and action_match
        and duplicates_ok
        and false_links == 0
        and observation.unsupported_claims == 0
    )
    return ok(
        CompilerScoreReport(
            case_id=judgment.case_id,
            outcome="pass" if clean else "fail",
            required=len(judgment.required_slices),
            retained=retained,
            relocated=relocated,
            archived=archived,
            missing=missing,
            corrupt=corrupt,
            unresolved_attachment=unresolved,
            table_retained=table_required == table_retained_count,
            image_retained=image_required == image_retained_count,
            action_match=action_match,
            action_matrix=action_matrix,
            duplicates_introduced=observation.introduced_duplicates,
            duplicates_allowed=judgment.allowed_duplicates,
            false_links=false_links,
            relation_precision=relation_precision,
            relation_recall=relation_recall,
            entity_precision=entity_precision,
            entity_recall=entity_recall,
            unsupported_claims=observation.unsupported_claims,
            falsified_literals=falsified,
            post_review_edits=observation.human_review_edits,
            cost_per_integrated_source_ms=cost_per_integrated_source,
        )
    )


__all__ = ["score_compiler"]
