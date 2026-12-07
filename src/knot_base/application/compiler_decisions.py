"""Deterministic, evidence-backed integration decisions.

The offline engine prefers continuation and enrichment. It never treats a ranked hit,
an empty search or a model suggestion as proof; incomplete checks become ``SKIP`` and
stay in the overview.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from knot_base.domain.compilation import (
    CompilationAction,
    CompilationLimits,
    CompilationSnapshot,
    ExtractedCandidate,
    GroundedTopic,
    OriginKind,
    Suggestion,
    TopicDecision,
    TopicGroup,
)
from knot_base.domain.identity import NoteId

_DATES = re.compile(r"\b(?:19|20)\d{2}\b")
_CONFLICT_MARKERS = (
    "before",
    "after",
    "earlier",
    "later",
    "increased",
    "decreased",
    "higher",
    "lower",
    "ранее",
    "позже",
    "больше",
    "меньше",
    "выше",
    "ниже",
)
_OPINION_MARKERS = ("i think", "in my opinion", "arguably", "мне кажется", "по-моему", "вероятно")
_METHOD_LABELS = ("method", "procedure", "workflow", "algorithm", "recipe", "step", "метод", "процедура")
_REFERENCE_LABELS = ("reference", "references", "bibliography", "sources", "citations", "источники")


def _normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _slug(value: str) -> str:
    collapsed = re.sub(r"[^a-z0-9]+", "-", _normalize(value)).strip("-")
    return collapsed[:48] or "section"


def _origin(text: str) -> OriginKind:
    lowered = _normalize(text)
    if any(marker in lowered for marker in _OPINION_MARKERS):
        return "source_author_opinion"
    return "original_evidence"


def _role(group: TopicGroup) -> str:
    label = _normalize(group.heading_path[-1]) if group.heading_path else ""
    if group.kind == "reference" or any(marker in label for marker in _REFERENCE_LABELS):
        return "reference"
    if group.kind in {"code", "formula", "sequence"} or any(marker in label for marker in _METHOD_LABELS):
        return "method"
    return "concept"


def _evidence_keys(topic: GroundedTopic) -> tuple[str, ...]:
    return tuple(
        sorted(
            {f"{citation.note_id}:{citation.span.start_byte}-{citation.span.end_byte}" for citation in topic.citations}
        )
    )


def _dated_conflict(text: str) -> bool:
    lowered = _normalize(text)
    return len(set(_DATES.findall(lowered))) >= 2 and any(marker in lowered for marker in _CONFLICT_MARKERS)


def _unique_target(topic: GroundedTopic, self_id: NoteId | None) -> str | None:
    targets = {
        str(citation.note_id)
        for citation in topic.citations
        if citation.note_id is not None and citation.note_id != self_id
    }
    if len(targets) == 1:
        return next(iter(targets))
    return None


def extract_candidates(
    snapshot: CompilationSnapshot,
    grounded: tuple[GroundedTopic, ...],
) -> tuple[ExtractedCandidate, ...]:
    candidates: list[ExtractedCandidate] = []
    for topic in grounded:
        if not topic.group.heading_path:
            continue
        headline = topic.group.heading_path[-1]
        candidates.append(
            ExtractedCandidate(
                key=f"candidate-{topic.group.key}",
                topic_key=topic.group.key,
                headline=headline,
                origin=_origin(topic.group.text),
                explicit=True,
                evidence_keys=_evidence_keys(topic),
                comparator="temporal" if _dated_conflict(topic.group.text) else None,
            )
        )
    return tuple(sorted(candidates, key=lambda item: item.key))


def _suggestion_for(topic_key: str, suggestions: tuple[Suggestion, ...]) -> Suggestion | None:
    matches = [suggestion for suggestion in suggestions if suggestion.topic_key == topic_key]
    return matches[0] if len(matches) == 1 else None


def _decision(
    action: CompilationAction,
    topic: GroundedTopic,
    *,
    reason: str,
    target_note_id: str | None = None,
    origin: OriginKind = "original_evidence",
    explicit: bool = True,
    comparator: str | None = None,
    status: Literal["proposed", "blocked", "skipped"] = "proposed",
) -> TopicDecision:
    target = NoteId.parse(target_note_id) if target_note_id is not None else None
    return TopicDecision(
        action=action,
        topic_key=topic.group.key,
        subject_key=_normalize(topic.group.heading_path[-1]) if topic.group.heading_path else "overview",
        reason=reason,
        source_ordinals=topic.group.ordinals,
        evidence_ids=_evidence_keys(topic),
        target_note_id=target,
        target_slot=f"{_role(topic.group)}-{_slug(topic.group.heading_path[-1])}"
        if topic.group.heading_path
        else "overview",
        origin=origin,
        explicit=explicit,
        status=status,
        comparator=comparator,
    )


def _suggestion_allowed(
    snapshot: CompilationSnapshot,
    topic: GroundedTopic,
    action: CompilationAction,
    *,
    created: int,
    limits: CompilationLimits,
) -> bool:
    """A suggestion may only confirm a decision the deterministic rules already permit.

    Model output is an untrusted hint: it cannot turn stale, partial, ambiguous or
    low-value material into an actionable note, and it cannot exceed the run budget.
    """

    if topic.status in {"stale", "unavailable", "partial"}:
        return False
    if not topic.group.heading_path:
        return False
    if action == "SKIP":
        return True
    if action == "CREATE":
        return (
            topic.status == "empty" and snapshot.complete and topic.group.substantive and created < limits.max_new_notes
        )
    if action in {"ENRICH", "LINK"}:
        return _unique_target(topic, snapshot.note_id) is not None
    if action == "RECONCILE":
        return _dated_conflict(topic.group.text)
    return False


def decide_topics(
    snapshot: CompilationSnapshot,
    grounded_topics: tuple[GroundedTopic, ...],
    suggestions: tuple[Suggestion, ...] = (),
    limits: CompilationLimits | None = None,
) -> tuple[TopicDecision, ...]:
    active_limits = limits if limits is not None else CompilationLimits()
    decisions: list[TopicDecision] = []
    created = 0
    for topic in sorted(grounded_topics, key=lambda item: (item.group.ordinals[0], item.group.key)):
        group = topic.group
        if not group.heading_path:
            decisions.append(_decision("SKIP", topic, reason="preamble_stays_in_overview", status="skipped"))
            continue
        suggestion = _suggestion_for(group.key, suggestions)
        if (
            suggestion is not None
            and suggestion.kind == "action"
            and suggestion.action is not None
            and _suggestion_allowed(
                snapshot,
                topic,
                suggestion.action,
                created=created,
                limits=active_limits,
            )
        ):
            action = suggestion.action
            decisions.append(
                _decision(
                    action,
                    topic,
                    reason="authorized_inference_suggestion",
                    target_note_id=_unique_target(topic, snapshot.note_id) if action in {"ENRICH", "LINK"} else None,
                    origin="inferred_relationship",
                    explicit=False,
                    status="proposed",
                )
            )
            if action == "CREATE":
                created += 1
            continue
        if topic.status in {"stale", "unavailable"}:
            decisions.append(
                _decision(
                    "SKIP",
                    topic,
                    reason="evidence_unavailable" if topic.status == "unavailable" else "stale_evidence",
                    status="blocked",
                )
            )
            continue
        if topic.status == "partial":
            decisions.append(_decision("SKIP", topic, reason="duplicate_check_incomplete", status="skipped"))
            continue
        if _dated_conflict(group.text):
            decisions.append(
                _decision(
                    "RECONCILE",
                    topic,
                    reason="conflicting_dated_claims_require_review",
                    comparator="temporal",
                    status="proposed",
                )
            )
            continue
        if topic.status == "empty" and not group.substantive:
            decisions.append(_decision("SKIP", topic, reason="no_standalone_value", status="skipped"))
            continue
        target = _unique_target(topic, snapshot.note_id)
        if topic.confidence == "exact_alias" and target is not None:
            decisions.append(
                _decision(
                    "ENRICH",
                    topic,
                    reason="unique_existing_concept",
                    target_note_id=target,
                )
            )
            continue
        if topic.confidence == "exact_alias" and target is None:
            decisions.append(_decision("SKIP", topic, reason="ambiguous_duplicate_title", status="skipped"))
            continue
        if target is not None:
            action = "ENRICH" if group.substantive else "LINK"
            decisions.append(
                _decision(
                    action,
                    topic,
                    reason="unique_grounded_target",
                    target_note_id=target,
                )
            )
            continue
        if topic.status == "empty" and snapshot.complete and group.substantive:
            if created >= active_limits.max_new_notes:
                decisions.append(_decision("SKIP", topic, reason="new_note_budget_exhausted", status="skipped"))
                continue
            created += 1
            decisions.append(_decision("CREATE", topic, reason="standalone_section_with_complete_checks"))
            continue
        decisions.append(_decision("SKIP", topic, reason="insufficient_grounding", status="skipped"))
    return tuple(decisions)


__all__ = ["decide_topics", "extract_candidates"]
