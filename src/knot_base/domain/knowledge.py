"""Canonical knowledge values: notes, claims, relations and review state.

These values describe knowledge, not derived index data. Canonical note identity is a
``NoteId``; claims and relations carry their own UUIDv4 namespaces so a claim endpoint can
always be projected back to its owning note without being confused with it. Review state
(publication), the epistemic quality of an assertion, and the way the relation was
established (explicit/inferred/verified/rejected) are deliberately independent axes; none
of them is a write permit. See ``domain/provenance.py`` for evidence and lineage.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Self

from knot_base.domain.identity import ContentHash, NoteId, SourceId, VaultRelativePath

NoteKind = Literal["overview", "concept", "method", "reference", "trail", "source"]
RelationKind = Literal[
    "references",
    "supports",
    "contradicts",
    "depends_on",
    "part_of",
    "similar_to",
    "derived_from",
    "supersedes",
]
RelationStatus = Literal["explicit", "inferred", "verified", "rejected"]
EpistemicStatus = Literal["asserted", "uncertain", "disputed", "withdrawn"]
PublicationState = Literal["unreviewed", "accepted", "rejected"]
ClaimOrigin = Literal["human_statement", "source_assertion", "agent_suggestion"]
EndpointKind = Literal["note", "claim"]
DecisionSubjectKind = Literal["claim", "relation"]
DecisionOutcome = Literal["accepted", "rejected"]

NOTE_KINDS = frozenset({"overview", "concept", "method", "reference", "trail", "source"})
RELATION_KINDS = frozenset(
    {
        "references",
        "supports",
        "contradicts",
        "depends_on",
        "part_of",
        "similar_to",
        "derived_from",
        "supersedes",
    }
)
RELATION_STATUSES = frozenset({"explicit", "inferred", "verified", "rejected"})
EPISTEMIC_STATUSES = frozenset({"asserted", "uncertain", "disputed", "withdrawn"})
PUBLICATION_STATES = frozenset({"unreviewed", "accepted", "rejected"})
CLAIM_ORIGINS = frozenset({"human_statement", "source_assertion", "agent_suggestion"})
DECISION_OUTCOMES = frozenset({"accepted", "rejected"})
SYMMETRIC_RELATION_KINDS = frozenset({"contradicts", "similar_to"})
CLAIM_ENDPOINT_ONLY_KINDS = frozenset({"supports", "contradicts", "supersedes"})

_UTC_TIMESTAMP = re.compile(
    r"^(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})T"
    r"(?P<hour>\d{2}):(?P<minute>\d{2}):(?P<second>\d{2})"
    r"(?:\.(?P<fraction>\d{1,6}))?Z$"
)


def _is_canonical_uuid4(value: str) -> bool:
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return False
    return parsed.version == 4 and parsed.variant == uuid.RFC_4122 and str(parsed) == value


@dataclass(frozen=True, slots=True, order=True)
class _Uuid4Value:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not _is_canonical_uuid4(self.value):
            raise ValueError("knowledge id must be a canonical lowercase UUIDv4")

    @classmethod
    def parse(cls, raw: str) -> Self:
        return cls(raw)

    @classmethod
    def from_uuid(cls, value: uuid.UUID) -> Self:
        if value.version != 4 or value.variant != uuid.RFC_4122:
            raise ValueError("knowledge id must be UUIDv4")
        return cls(str(value))

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True, order=True)
class ClaimId(_Uuid4Value):
    """Identity of one assertion; distinct from the note that hosts it."""


@dataclass(frozen=True, slots=True, order=True)
class RelationId(_Uuid4Value):
    """Identity of one directed typed relation assertion."""


@dataclass(frozen=True, slots=True, order=True)
class EvidenceId(_Uuid4Value):
    """Identity of one source-byte or note-structure evidence anchor."""


@dataclass(frozen=True, slots=True, order=True)
class DecisionId(_Uuid4Value):
    """Identity of one recorded review decision."""


@dataclass(frozen=True, slots=True, order=True)
class TransformationId(_Uuid4Value):
    """Identity of one immutable source-to-output transformation map."""


@dataclass(frozen=True, slots=True, order=True)
class ProvenanceEventId(_Uuid4Value):
    """Identity of one immutable provenance event."""


def _parse_utc(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be text")
    match = _UTC_TIMESTAMP.match(value)
    if match is None:
        raise ValueError("timestamp must be a UTC instant of the form YYYY-MM-DDTHH:MM:SS[.ffffff]Z")
    fraction = match.group("fraction") or ""
    try:
        return datetime(
            int(match.group("year")),
            int(match.group("month")),
            int(match.group("day")),
            int(match.group("hour")),
            int(match.group("minute")),
            int(match.group("second")),
            int(fraction.ljust(6, "0")) if fraction else 0,
        )
    except ValueError as exc:
        raise ValueError("timestamp is not a valid calendar instant") from exc


def normalize_utc(value: str) -> str:
    """Parse and normalize an optional-fraction UTC timestamp.

    A zero fraction stays in the compact ``...:SSZ`` spelling; a nonzero fraction is
    normalized to six digits. The result is stable across devices and JSON round trips.
    """

    _parse_utc(value)
    match = _UTC_TIMESTAMP.match(value)
    assert match is not None
    fraction = match.group("fraction") or ""
    suffix = f".{fraction.ljust(6, '0')}" if fraction and int(fraction) else ""
    return (
        f"{match.group('year')}-{match.group('month')}-{match.group('day')}T"
        f"{match.group('hour')}:{match.group('minute')}:{match.group('second')}{suffix}Z"
    )


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonempty text")
    if "\x00" in value:
        raise ValueError(f"{field} contains a control character")
    return value


def _require_label(value: str, field: str) -> str:
    text = _require_text(value, field)
    if "\n" in text or "\r" in text or "\t" in text:
        raise ValueError(f"{field} must be a single-line label")
    return text


def _sorted_unique_evidence(ids: tuple[EvidenceId, ...]) -> tuple[EvidenceId, ...]:
    if not isinstance(ids, tuple):
        raise ValueError("evidence ids must be a tuple")
    if any(not isinstance(item, EvidenceId) for item in ids):
        raise ValueError("evidence ids must be EvidenceId values")
    if ids != tuple(sorted(ids)):
        raise ValueError("evidence ids must be sorted")
    if len({item.value for item in ids}) != len(ids):
        raise ValueError("evidence ids must be unique")
    return ids


@dataclass(frozen=True, slots=True)
class TemporalContext:
    """Optional observation and half-open validity time for an assertion.

    ``observed_at`` records when the assertion was observed; ``valid_from``/``valid_until``
    describe when the asserted fact is considered to hold. The two axes are independent.
    ``software``/``version`` are an exact applicability condition, not a version range.
    """

    observed_at: str | None = None
    valid_from: str | None = None
    valid_until: str | None = None
    software: str | None = None
    version: str | None = None

    def __post_init__(self) -> None:
        for field in ("observed_at", "valid_from", "valid_until"):
            raw = getattr(self, field)
            if raw is not None:
                object.__setattr__(self, field, normalize_utc(raw))
        start = _parse_utc(self.valid_from) if self.valid_from is not None else None
        end = _parse_utc(self.valid_until) if self.valid_until is not None else None
        if start is not None and end is not None and start >= end:
            raise ValueError("valid_from must be earlier than valid_until")
        if self.software is None and self.version is None:
            return
        if self.software is None or self.version is None:
            raise ValueError("software and version must be provided together")
        object.__setattr__(self, "software", _require_label(self.software, "software"))
        object.__setattr__(self, "version", _require_label(self.version, "version"))

    @property
    def unfiltered(self) -> bool:
        return self == TemporalContext()

    def observation_key(self) -> datetime | None:
        return _parse_utc(self.observed_at) if self.observed_at is not None else None

    def validity(self) -> tuple[datetime | None, datetime | None]:
        start = _parse_utc(self.valid_from) if self.valid_from is not None else None
        end = _parse_utc(self.valid_until) if self.valid_until is not None else None
        return start, end


@dataclass(frozen=True, slots=True)
class Publication:
    """Human review state of a claim or relation; never an authorization token."""

    state: PublicationState
    decision_id: DecisionId | None = None

    def __post_init__(self) -> None:
        if self.state not in PUBLICATION_STATES:
            raise ValueError("unknown publication state")
        if self.state == "unreviewed":
            if self.decision_id is not None:
                raise ValueError("unreviewed publication cannot reference a decision")
            return
        if self.decision_id is None:
            raise ValueError("accepted or rejected publication requires a decision")


@dataclass(frozen=True, slots=True, order=True)
class EvidenceDigest:
    id: EvidenceId
    digest: ContentHash


@dataclass(frozen=True, slots=True, order=True)
class ClaimDigest:
    id: ClaimId
    digest: ContentHash


def _check_digests(items: tuple[EvidenceDigest, ...] | tuple[ClaimDigest, ...], field: str) -> None:
    if not isinstance(items, tuple):
        raise ValueError(f"{field} must be a tuple")
    if items != tuple(sorted(items, key=lambda item: item.id)):
        raise ValueError(f"{field} must be sorted by id")
    if len({item.id.value for item in items}) != len(items):
        raise ValueError(f"{field} must not repeat an id")


@dataclass(frozen=True, slots=True)
class Decision:
    """Descriptive review provenance for an accepted or rejected subject.

    A decision binds the exact subject digest and evidence digests that were reviewed. It
    records what a human reported; it does not authenticate the actor and it cannot mint an
    apply permit.
    """

    id: DecisionId
    subject_kind: DecisionSubjectKind
    subject_id: ClaimId | RelationId
    subject_digest: ContentHash
    evidence_digests: tuple[EvidenceDigest, ...]
    endpoint_claim_digests: tuple[ClaimDigest, ...]
    outcome: DecisionOutcome
    decided_at: str
    actor_label: str
    rationale: str

    def __post_init__(self) -> None:
        if self.subject_kind not in {"claim", "relation"}:
            raise ValueError("unknown decision subject kind")
        if self.subject_kind == "claim" and not isinstance(self.subject_id, ClaimId):
            raise ValueError("a claim decision requires a claim id")
        if self.subject_kind == "relation" and not isinstance(self.subject_id, RelationId):
            raise ValueError("a relation decision requires a relation id")
        if self.outcome not in DECISION_OUTCOMES:
            raise ValueError("unknown decision outcome")
        object.__setattr__(self, "decided_at", normalize_utc(self.decided_at))
        object.__setattr__(self, "actor_label", _require_label(self.actor_label, "actor label"))
        object.__setattr__(self, "rationale", _require_text(self.rationale, "decision rationale"))
        _check_digests(self.evidence_digests, "evidence digests")
        _check_digests(self.endpoint_claim_digests, "endpoint claim digests")
        if self.subject_kind == "claim" and self.endpoint_claim_digests:
            raise ValueError("a claim decision cannot carry endpoint claim digests")


@dataclass(frozen=True, slots=True)
class Note:
    """Readable canonical note projection; structural children stay derived."""

    id: NoteId
    kind: NoteKind
    title: str
    path: VaultRelativePath
    snapshot_hash: ContentHash
    aliases: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in NOTE_KINDS:
            raise ValueError("unknown note kind")
        object.__setattr__(self, "title", _require_label(self.title, "note title").strip())
        if not isinstance(self.aliases, tuple):
            raise ValueError("note aliases must be a tuple")
        labels: list[str] = []
        for alias in self.aliases:
            label = _require_label(alias, "note alias").strip()
            if label in labels:
                raise ValueError("note aliases must be unique")
            labels.append(label)
        object.__setattr__(self, "aliases", tuple(labels))


@dataclass(frozen=True, slots=True)
class EntityAlias:
    """A display name scoped to exactly one canonical note UUID."""

    note_id: NoteId
    label: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "label", _require_label(self.label, "alias label").strip())


@dataclass(frozen=True, slots=True)
class NoteEndpoint:
    kind: Literal["note"]
    id: NoteId

    def __post_init__(self) -> None:
        if self.kind != "note":
            raise ValueError("note endpoint kind must be 'note'")
        if not isinstance(self.id, NoteId):
            raise ValueError("note endpoint requires a NoteId")


@dataclass(frozen=True, slots=True)
class ClaimEndpoint:
    kind: Literal["claim"]
    id: ClaimId

    def __post_init__(self) -> None:
        if self.kind != "claim":
            raise ValueError("claim endpoint kind must be 'claim'")
        if not isinstance(self.id, ClaimId):
            raise ValueError("claim endpoint requires a ClaimId")


Endpoint = NoteEndpoint | ClaimEndpoint


def endpoint_kind(endpoint: Endpoint) -> EndpointKind:
    return "note" if isinstance(endpoint, NoteEndpoint) else "claim"


def endpoint_id(endpoint: Endpoint) -> NoteId | ClaimId:
    return endpoint.id


def project_endpoint_note(endpoint: Endpoint, claim_notes: Mapping[ClaimId, NoteId]) -> NoteId:
    """Project a claim endpoint onto its owning note for navigation only."""

    if isinstance(endpoint, NoteEndpoint):
        return endpoint.id
    note_id = claim_notes.get(endpoint.id)
    if note_id is None:
        raise KeyError(f"claim endpoint {endpoint.id} has no owning note")
    return note_id


@dataclass(frozen=True, slots=True)
class TrailStep:
    target_note_id: NoteId
    explanation: str
    evidence_ids: tuple[EvidenceId, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "explanation", _require_text(self.explanation, "trail explanation").strip())
        _sorted_unique_evidence(self.evidence_ids)


@dataclass(frozen=True, slots=True)
class KnowledgeTrail:
    """A Memex-style ordered reading path stored in ordinary Markdown."""

    note_id: NoteId
    steps: tuple[TrailStep, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.steps, tuple):
            raise ValueError("trail steps must be a tuple")
        if any(not isinstance(step, TrailStep) for step in self.steps):
            raise ValueError("trail steps must be TrailStep values")


@dataclass(frozen=True, slots=True)
class Claim:
    id: ClaimId
    note_id: NoteId
    statement: str
    origin: ClaimOrigin
    epistemic_status: EpistemicStatus
    evidence_ids: tuple[EvidenceId, ...]
    temporal: TemporalContext
    publication: Publication

    def __post_init__(self) -> None:
        if self.origin not in CLAIM_ORIGINS:
            raise ValueError("unknown claim origin")
        if self.epistemic_status not in EPISTEMIC_STATUSES:
            raise ValueError("unknown epistemic status")
        object.__setattr__(self, "statement", _require_text(self.statement, "claim statement").strip())
        _sorted_unique_evidence(self.evidence_ids)


@dataclass(frozen=True, slots=True)
class Relation:
    id: RelationId
    source: Endpoint
    target: Endpoint
    kind: RelationKind
    status: RelationStatus
    epistemic_status: EpistemicStatus
    evidence_ids: tuple[EvidenceId, ...]
    temporal: TemporalContext
    publication: Publication

    def __post_init__(self) -> None:
        if self.kind not in RELATION_KINDS:
            raise ValueError("unknown relation kind")
        if self.status not in RELATION_STATUSES:
            raise ValueError("unknown relation status")
        if self.epistemic_status not in EPISTEMIC_STATUSES:
            raise ValueError("unknown epistemic status")
        if not isinstance(self.source, (NoteEndpoint, ClaimEndpoint)):
            raise ValueError("relation source must be a typed endpoint")
        if not isinstance(self.target, (NoteEndpoint, ClaimEndpoint)):
            raise ValueError("relation target must be a typed endpoint")
        if self.source == self.target:
            raise ValueError("a relation cannot target itself")
        if self.kind in CLAIM_ENDPOINT_ONLY_KINDS and not (
            isinstance(self.source, ClaimEndpoint) and isinstance(self.target, ClaimEndpoint)
        ):
            raise ValueError(f"relation kind {self.kind} requires claim endpoints")
        _sorted_unique_evidence(self.evidence_ids)

    @property
    def symmetric(self) -> bool:
        return self.kind in SYMMETRIC_RELATION_KINDS

    def note_for(self, endpoint: Endpoint, claim_notes: Mapping[ClaimId, NoteId]) -> NoteId:
        return project_endpoint_note(endpoint, claim_notes)


@dataclass(frozen=True, slots=True)
class Policy:
    """Project policy record; it can only restate the system safety floor."""

    key: str
    preserve_originals: bool
    human_approval_required: bool
    summary: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "key", _require_label(self.key, "policy key").strip())
        if self.preserve_originals is not True:
            raise ValueError("policy must preserve originals")
        if self.human_approval_required is not True:
            raise ValueError("policy must require human approval")
        object.__setattr__(self, "summary", _require_text(self.summary, "policy summary").strip())


__all__ = [
    "CLAIM_ENDPOINT_ONLY_KINDS",
    "CLAIM_ORIGINS",
    "DECISION_OUTCOMES",
    "EPISTEMIC_STATUSES",
    "NOTE_KINDS",
    "PUBLICATION_STATES",
    "RELATION_KINDS",
    "RELATION_STATUSES",
    "SYMMETRIC_RELATION_KINDS",
    "Claim",
    "ClaimDigest",
    "ClaimEndpoint",
    "ClaimId",
    "Decision",
    "DecisionId",
    "DecisionOutcome",
    "DecisionSubjectKind",
    "Endpoint",
    "EndpointKind",
    "EntityAlias",
    "EpistemicStatus",
    "EvidenceDigest",
    "EvidenceId",
    "KnowledgeTrail",
    "Note",
    "NoteEndpoint",
    "NoteKind",
    "Policy",
    "ProvenanceEventId",
    "Publication",
    "PublicationState",
    "Relation",
    "RelationId",
    "RelationKind",
    "RelationStatus",
    "SourceId",
    "TemporalContext",
    "TrailStep",
    "TransformationId",
    "endpoint_id",
    "endpoint_kind",
    "normalize_utc",
    "project_endpoint_note",
]
