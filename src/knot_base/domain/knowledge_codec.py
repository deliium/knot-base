"""Strict, non-writing codecs for portable knowledge records.

The authoritative representation is one UTF-8 JSON envelope per record under
``.knowledge/``. Decoding never rewrites the vault: valid schema-version-2 records become
typed values, recognised schema-version-1 records become read-only legacy views with a
migration preview, and everything else is quarantined with a stable classification.
Encoding is deterministic so two devices see identical bytes for identical values.
"""

from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal, cast

from knot_base.domain.identity import (
    ContentHash,
    NoteId,
    SourceId,
    StructuralNodeId,
    VaultRelativePath,
)
from knot_base.domain.knowledge import (
    CLAIM_ORIGINS,
    DECISION_OUTCOMES,
    EPISTEMIC_STATUSES,
    PUBLICATION_STATES,
    RELATION_KINDS,
    RELATION_STATUSES,
    Claim,
    ClaimDigest,
    ClaimEndpoint,
    ClaimId,
    ClaimOrigin,
    Decision,
    DecisionId,
    DecisionOutcome,
    DecisionSubjectKind,
    EpistemicStatus,
    EvidenceDigest,
    EvidenceId,
    NoteEndpoint,
    Policy,
    ProvenanceEventId,
    Publication,
    PublicationState,
    Relation,
    RelationId,
    RelationKind,
    RelationStatus,
    TemporalContext,
    TransformationId,
)
from knot_base.domain.provenance import (
    PROVENANCE_EVENT_KINDS,
    PROVENANCE_SUBJECT_KINDS,
    TRANSFORMATION_OPERATIONS,
    AnchorBinding,
    Evidence,
    HttpOrigin,
    NoteAnchor,
    ProvenanceEvent,
    ProvenanceEventKind,
    ProvenanceSubjectKind,
    Source,
    SourceAnchor,
    TransformationMap,
    TransformationOperation,
    VaultPathOrigin,
)
from knot_base.domain.records import ByteSpan, SectionLabel, SourceRef
from knot_base.domain.sources import MEDIA_SLUGS, source_id_for
from knot_base.domain.structure import SourceSpan

KNOWLEDGE_SCHEMA_VERSION = 2
LEGACY_SCHEMA_VERSION = 1
INTERCHANGE_SCHEMA_VERSION = 1

MAX_RECORD_BYTES: Final = 256 * 1024
MAX_RECORD_DEPTH: Final = 24
MAX_RECORD_LIST = 512
MAX_PROSE_BYTES: Final = 8 * 1024
MAX_INTERCHANGE_BYTES: Final = 64 * 1024 * 1024
MAX_INTERCHANGE_RECORDS: Final = 25_000

RecordType = Literal[
    "source",
    "evidence",
    "claim",
    "relation",
    "decision",
    "transformation",
    "event",
    "policy",
]
RECORD_TYPES = frozenset({"source", "evidence", "claim", "relation", "decision", "transformation", "event", "policy"})
_RECORD_DIRECTORIES: dict[str, str] = {
    "source": "sources",
    "evidence": "evidence",
    "claim": "claims",
    "relation": "relations",
    "decision": "decisions",
    "transformation": "transformations",
    "event": "events",
}

type TypedRecord = Source | Evidence | Claim | Relation | Decision | TransformationMap | ProvenanceEvent | Policy

_CONFLICT_MARKERS = ("<<<<<<< ", "||||||| ", "=======", ">>>>>>> ")


class _Refusal(Exception):
    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail)


@dataclass(frozen=True, slots=True)
class LegacyView:
    """Read-only v1 record with a migration preview; never promoted automatically."""

    path: VaultRelativePath
    record_type: str
    raw_text: str
    raw_digest: ContentHash
    proposed: tuple[tuple[str, str], ...]
    missing: tuple[str, ...]
    retained: tuple[str, ...]
    code: str = "legacy_record_needs_review"


@dataclass(frozen=True, slots=True)
class RecordRefusal:
    path: VaultRelativePath
    code: str
    detail: str


type RecordOutcome = TypedRecord | LegacyView | RecordRefusal


@dataclass(frozen=True, slots=True)
class InterchangeRecord:
    path: VaultRelativePath
    raw_text: str


@dataclass(frozen=True, slots=True)
class InterchangeSnapshot:
    path: VaultRelativePath
    sha256: ContentHash


@dataclass(frozen=True, slots=True)
class Interchange:
    records: tuple[InterchangeRecord, ...]
    snapshots: tuple[InterchangeSnapshot, ...]
    note_paths: tuple[VaultRelativePath, ...]


def record_type_of(record: TypedRecord) -> RecordType:
    if isinstance(record, Source):
        return "source"
    if isinstance(record, Evidence):
        return "evidence"
    if isinstance(record, Claim):
        return "claim"
    if isinstance(record, Relation):
        return "relation"
    if isinstance(record, Decision):
        return "decision"
    if isinstance(record, TransformationMap):
        return "transformation"
    if isinstance(record, ProvenanceEvent):
        return "event"
    return "policy"


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _pretty_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def _check_depth(text: str) -> None:
    depth = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
            if depth > MAX_RECORD_DEPTH:
                raise _Refusal("knowledge_limit", "nesting_too_deep")
        elif char in "}]":
            depth -= 1


def _pairs_hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _Refusal("invalid_knowledge_record", "duplicate_key")
        result[key] = value
    return result


def _reject_constant(value: str) -> object:
    raise _Refusal("invalid_knowledge_record", "non_finite_number")


def _reject_surrogates(value: object) -> None:
    if isinstance(value, str):
        if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
            raise _Refusal("invalid_knowledge_record", "invalid_unicode")
    elif isinstance(value, dict):
        for key, item in value.items():
            _reject_surrogates(key)
            _reject_surrogates(item)
    elif isinstance(value, list):
        for item in value:
            _reject_surrogates(item)


def contains_conflict_markers(text: str) -> bool:
    """Detect Git markers only at a line start outside a JSON string."""

    in_string = False
    escaped = False
    line_start = True
    index = 0
    while index < len(text):
        if line_start and not in_string and any(text.startswith(marker, index) for marker in _CONFLICT_MARKERS):
            return True
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        line_start = char in "\r\n"
        index += 1
    return False


def _parse_envelope(raw: bytes) -> dict[str, object]:
    if len(raw) > MAX_RECORD_BYTES:
        raise _Refusal("knowledge_limit", "record_too_large")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_utf8") from exc
    if contains_conflict_markers(text):
        raise _Refusal("knowledge_conflict", "git_conflict_markers")
    _check_depth(text)
    try:
        payload = json.loads(text, object_pairs_hook=_pairs_hook, parse_constant=_reject_constant)
    except _Refusal:
        raise
    except (ValueError, json.JSONDecodeError) as exc:
        raise _Refusal("invalid_knowledge_record", "malformed_json") from exc
    if not isinstance(payload, dict):
        raise _Refusal("invalid_knowledge_record", "record_must_be_an_object")
    _reject_surrogates(payload)
    return payload


def _expect_object(value: object, field: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise _Refusal("invalid_knowledge_record", f"{field}_must_be_an_object")
    return value


def _expect_exact_keys(value: dict[str, object], keys: tuple[str, ...], field: str) -> None:
    present = set(value)
    expected = set(keys)
    if present != expected:
        if present - expected:
            raise _Refusal("invalid_knowledge_record", f"{field}_unknown_field")
        raise _Refusal("invalid_knowledge_record", f"{field}_missing_field")


def _expect_text(value: object, field: str, *, prose: bool = False, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_knowledge_record", f"{field}_must_be_text")
    if not allow_empty and not value.strip():
        raise _Refusal("invalid_knowledge_record", f"{field}_must_be_nonempty")
    if len(value.encode("utf-8")) > MAX_PROSE_BYTES:
        raise _Refusal("knowledge_limit", f"{field}_too_large")
    for char in value:
        if unicodedata.category(char) == "Cc" and not (prose and char in "\n\r\t"):
            raise _Refusal("invalid_knowledge_record", f"{field}_control_character")
    return value


def _expect_label(value: object, field: str) -> str:
    text = _expect_text(value, field)
    if any(char in text for char in "\n\r\t"):
        raise _Refusal("invalid_knowledge_record", f"{field}_must_be_single_line")
    return text


def _expect_int(value: object, field: str, *, minimum: int | None = None) -> int:
    if type(value) is not int:
        raise _Refusal("invalid_knowledge_record", f"{field}_must_be_an_integer")
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_knowledge_record", f"{field}_out_of_range")
    return value


def _expect_bool(value: object, field: str) -> bool:
    if type(value) is not bool:
        raise _Refusal("invalid_knowledge_record", f"{field}_must_be_boolean")
    return value


def _expect_nullable_text(value: object, field: str) -> str | None:
    if value is None:
        return None
    return _expect_text(value, field)


def _expect_list(value: object, field: str) -> list[object]:
    if not isinstance(value, list):
        raise _Refusal("invalid_knowledge_record", f"{field}_must_be_a_list")
    if len(value) > MAX_RECORD_LIST:
        raise _Refusal("knowledge_limit", f"{field}_too_many_items")
    return value


def _expect_enum(value: object, allowed: frozenset[str], field: str, code: str = "invalid_knowledge_record") -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(code, f"{field}_unsupported")
    return value


def _expect_uuid(value: object, field: str) -> str:
    return _expect_label(value, field)


def _expect_evidence_ids(value: object) -> tuple[EvidenceId, ...]:
    items = _expect_list(value, "evidence_ids")
    parsed = [EvidenceId.parse(_expect_uuid(item, "evidence_ids")) for item in items]
    if len({item.value for item in parsed}) != len(parsed):
        raise _Refusal("invalid_knowledge_record", "duplicate_evidence_id")
    return tuple(sorted(parsed))


def _decode_temporal(value: object) -> TemporalContext:
    payload = _expect_object(value, "temporal")
    _expect_exact_keys(payload, ("observed_at", "valid_from", "valid_until", "software", "version"), "temporal")
    try:
        return TemporalContext(
            observed_at=_expect_nullable_text(payload["observed_at"], "observed_at"),
            valid_from=_expect_nullable_text(payload["valid_from"], "valid_from"),
            valid_until=_expect_nullable_text(payload["valid_until"], "valid_until"),
            software=_expect_nullable_text(payload["software"], "software"),
            version=_expect_nullable_text(payload["version"], "version"),
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_timestamp", "invalid_temporal_context") from exc


def _decode_publication(value: object) -> Publication:
    payload = _expect_object(value, "publication")
    _expect_exact_keys(payload, ("state", "decision_id"), "publication")
    state = _expect_enum(payload["state"], PUBLICATION_STATES, "publication.state")
    raw_decision = payload["decision_id"]
    decision_id = None if raw_decision is None else DecisionId.parse(_expect_uuid(raw_decision, "decision_id"))
    try:
        return Publication(cast("PublicationState", state), decision_id=decision_id)
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_publication") from exc


def _decode_span(value: object) -> SourceSpan:
    payload = _expect_object(value, "span")
    _expect_exact_keys(
        payload,
        ("start_byte", "end_byte", "start_line", "end_line", "start_column", "end_column"),
        "span",
    )
    try:
        return SourceSpan(
            start_byte=_expect_int(payload["start_byte"], "span.start_byte", minimum=0),
            end_byte=_expect_int(payload["end_byte"], "span.end_byte", minimum=0),
            start_line=_expect_int(payload["start_line"], "span.start_line", minimum=1),
            end_line=_expect_int(payload["end_line"], "span.end_line", minimum=1),
            start_column=_expect_int(payload["start_column"], "span.start_column", minimum=0),
            end_column=_expect_int(payload["end_column"], "span.end_column", minimum=0),
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_span") from exc


def _decode_byte_span(value: object) -> ByteSpan:
    payload = _expect_object(value, "byte_span")
    _expect_exact_keys(payload, ("start", "end"), "byte_span")
    try:
        return ByteSpan(
            _expect_int(payload["start"], "byte_span.start", minimum=0),
            _expect_int(payload["end"], "byte_span.end", minimum=0),
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_span") from exc


def _decode_origin(value: object) -> VaultPathOrigin | HttpOrigin:
    payload = _expect_object(value, "origin")
    kind = _expect_label(payload.get("kind"), "origin.kind")
    if kind == "vault_path":
        _expect_exact_keys(payload, ("kind", "path"), "origin")
        try:
            return VaultPathOrigin("vault_path", VaultRelativePath(_expect_label(payload["path"], "origin.path")))
        except ValueError as exc:
            raise _Refusal("invalid_knowledge_record", "invalid_origin") from exc
    if kind == "http_uri":
        _expect_exact_keys(payload, ("kind", "uri"), "origin")
        try:
            return HttpOrigin("http_uri", _expect_text(payload["uri"], "origin.uri"))
        except ValueError as exc:
            raise _Refusal("invalid_knowledge_record", "invalid_origin") from exc
    raise _Refusal("invalid_knowledge_record", "unknown_origin_kind")


def _decode_source(payload: dict[str, object]) -> Source:
    _expect_exact_keys(
        payload,
        ("id", "content_hash", "media_type", "size", "origin", "archive_path", "attribution", "observed_at"),
        "source",
    )
    source_id = _expect_label(payload["id"], "source.id")
    if (
        len(source_id) > 128
        or not source_id.isascii()
        or any(char not in "-0123456789abcdefghijklmnopqrstuvwxyz" for char in source_id)
    ):
        raise _Refusal("invalid_knowledge_record", "invalid_source_id")
    content_hash = ContentHash.parse(_expect_label(payload["content_hash"], "content_hash"))
    media_type = _expect_label(payload["media_type"], "media_type")
    if media_type not in MEDIA_SLUGS:
        raise _Refusal("invalid_knowledge_record", "unknown_media_type")
    if source_id_for(content_hash, media_type) != source_id:
        raise _Refusal("invalid_knowledge_record", "source_id_does_not_match_content")
    archive_raw = payload["archive_path"]
    try:
        archive_path = None if archive_raw is None else VaultRelativePath(_expect_label(archive_raw, "archive_path"))
        ref = SourceRef(SourceId(source_id), content_hash, media_type, _expect_int(payload["size"], "size", minimum=0))
        return Source(
            ref,
            _decode_origin(payload["origin"]),
            archive_path,
            _expect_label(payload["attribution"], "attribution"),
            _expect_nullable_text(payload["observed_at"], "observed_at"),
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_source") from exc


def _decode_anchor(value: object) -> SourceAnchor | NoteAnchor:
    payload = _expect_object(value, "anchor")
    kind = _expect_label(payload.get("kind"), "anchor.kind")
    try:
        if kind == "source":
            _expect_exact_keys(payload, ("kind", "source_id", "snapshot_hash", "byte_span", "section_label"), "anchor")
            label_raw = payload["section_label"]
            return SourceAnchor(
                SourceId(_expect_label(payload["source_id"], "anchor.source_id")),
                ContentHash.parse(_expect_label(payload["snapshot_hash"], "anchor.snapshot_hash")),
                _decode_byte_span(payload["byte_span"]),
                None if label_raw is None else SectionLabel(_expect_text(label_raw, "anchor.section_label")),
            )
        if kind == "note":
            _expect_exact_keys(
                payload,
                (
                    "kind",
                    "note_id",
                    "node_id",
                    "snapshot_hash",
                    "span",
                    "tree_schema_version",
                    "parser_version",
                    "binding",
                ),
                "anchor",
            )
            return NoteAnchor(
                note_id=NoteId.parse(_expect_uuid(payload["note_id"], "anchor.note_id")),
                node_id=StructuralNodeId(_expect_label(payload["node_id"], "anchor.node_id")),
                snapshot_hash=ContentHash.parse(_expect_label(payload["snapshot_hash"], "anchor.snapshot_hash")),
                span=_decode_span(payload["span"]),
                tree_schema_version=_expect_int(payload["tree_schema_version"], "tree_schema_version", minimum=1),
                parser_version=_expect_label(payload["parser_version"], "parser_version"),
                binding=cast(
                    "AnchorBinding",
                    _expect_enum(payload["binding"], frozenset({"current", "archive"}), "binding"),
                ),
            )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_anchor") from exc
    raise _Refusal("invalid_knowledge_record", "unknown_anchor_kind")


def _decode_evidence(payload: dict[str, object]) -> Evidence:
    _expect_exact_keys(
        payload,
        ("id", "anchor", "excerpt_hash", "attachments", "attribution", "confidence", "temporal"),
        "evidence",
    )
    attachments_raw = _expect_list(payload["attachments"], "attachments")
    try:
        attachments = tuple(sorted(VaultRelativePath(_expect_label(item, "attachment")) for item in attachments_raw))
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_attachment_path") from exc
    if len({item.value for item in attachments}) != len(attachments):
        raise _Refusal("invalid_knowledge_record", "duplicate_attachment")
    confidence_raw = payload["confidence"]
    confidence: float | None = None
    if confidence_raw is not None:
        if isinstance(confidence_raw, bool) or not isinstance(confidence_raw, (int, float)):
            raise _Refusal("invalid_knowledge_record", "confidence_must_be_a_number")
        if not math.isfinite(float(confidence_raw)):
            raise _Refusal("invalid_knowledge_record", "confidence_must_be_finite")
        confidence = float(confidence_raw)
    try:
        return Evidence(
            id=EvidenceId.parse(_expect_uuid(payload["id"], "evidence.id")),
            anchor=_decode_anchor(payload["anchor"]),
            excerpt_hash=ContentHash.parse(_expect_label(payload["excerpt_hash"], "excerpt_hash")),
            attribution=_expect_label(payload["attribution"], "attribution"),
            temporal=_decode_temporal(payload["temporal"]),
            attachments=attachments,
            confidence=confidence,
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_evidence") from exc


def _decode_claim(payload: dict[str, object]) -> Claim:
    _expect_exact_keys(
        payload,
        ("id", "note_id", "statement", "origin", "epistemic_status", "evidence_ids", "temporal", "publication"),
        "claim",
    )
    try:
        return Claim(
            id=ClaimId.parse(_expect_uuid(payload["id"], "claim.id")),
            note_id=NoteId.parse(_expect_uuid(payload["note_id"], "claim.note_id")),
            statement=_expect_text(payload["statement"], "statement", prose=True),
            origin=cast("ClaimOrigin", _expect_enum(payload["origin"], CLAIM_ORIGINS, "origin")),
            epistemic_status=cast(
                "EpistemicStatus", _expect_enum(payload["epistemic_status"], EPISTEMIC_STATUSES, "epistemic_status")
            ),
            evidence_ids=_expect_evidence_ids(payload["evidence_ids"]),
            temporal=_decode_temporal(payload["temporal"]),
            publication=_decode_publication(payload["publication"]),
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_claim") from exc


def _decode_endpoint(value: object) -> NoteEndpoint | ClaimEndpoint:
    payload = _expect_object(value, "endpoint")
    kind = _expect_label(payload.get("kind"), "endpoint.kind")
    if kind == "note":
        _expect_exact_keys(payload, ("kind", "id"), "endpoint")
        return NoteEndpoint("note", NoteId.parse(_expect_uuid(payload["id"], "endpoint.id")))
    if kind == "claim":
        _expect_exact_keys(payload, ("kind", "id"), "endpoint")
        return ClaimEndpoint("claim", ClaimId.parse(_expect_uuid(payload["id"], "endpoint.id")))
    raise _Refusal("invalid_knowledge_record", "unknown_endpoint_kind")


def _decode_relation(payload: dict[str, object]) -> Relation:
    _expect_exact_keys(
        payload,
        (
            "id",
            "source",
            "target",
            "kind",
            "status",
            "epistemic_status",
            "evidence_ids",
            "temporal",
            "publication",
        ),
        "relation",
    )
    kind = _expect_enum(payload["kind"], RELATION_KINDS, "relation.kind", code="unsupported_relation_type")
    try:
        return Relation(
            id=RelationId.parse(_expect_uuid(payload["id"], "relation.id")),
            source=_decode_endpoint(payload["source"]),
            target=_decode_endpoint(payload["target"]),
            kind=cast("RelationKind", kind),
            status=cast("RelationStatus", _expect_enum(payload["status"], RELATION_STATUSES, "status")),
            epistemic_status=cast(
                "EpistemicStatus", _expect_enum(payload["epistemic_status"], EPISTEMIC_STATUSES, "epistemic_status")
            ),
            evidence_ids=_expect_evidence_ids(payload["evidence_ids"]),
            temporal=_decode_temporal(payload["temporal"]),
            publication=_decode_publication(payload["publication"]),
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_relation") from exc


def _decode_digests(value: object, field: str, id_type: Literal["evidence", "claim"]) -> tuple[object, ...]:
    items = _expect_list(value, field)
    parsed: list[EvidenceDigest | ClaimDigest] = []
    for item in items:
        payload = _expect_object(item, field)
        _expect_exact_keys(payload, ("id", "digest"), field)
        digest = ContentHash.parse(_expect_label(payload["digest"], f"{field}.digest"))
        if id_type == "evidence":
            parsed.append(EvidenceDigest(EvidenceId.parse(_expect_uuid(payload["id"], field)), digest))
        else:
            parsed.append(ClaimDigest(ClaimId.parse(_expect_uuid(payload["id"], field)), digest))
    ids = [str(item.id) for item in parsed]
    if len(set(ids)) != len(ids):
        raise _Refusal("invalid_knowledge_record", f"duplicate_{field}_id")
    return tuple(sorted(parsed, key=lambda item: item.id))


def _decode_decision(payload: dict[str, object]) -> Decision:
    _expect_exact_keys(
        payload,
        (
            "id",
            "subject_kind",
            "subject_id",
            "subject_digest",
            "evidence_digests",
            "endpoint_claim_digests",
            "outcome",
            "decided_at",
            "actor_label",
            "rationale",
        ),
        "decision",
    )
    subject_kind = _expect_enum(payload["subject_kind"], frozenset({"claim", "relation"}), "subject_kind")
    try:
        subject_id: ClaimId | RelationId
        if subject_kind == "claim":
            subject_id = ClaimId.parse(_expect_uuid(payload["subject_id"], "subject_id"))
        else:
            subject_id = RelationId.parse(_expect_uuid(payload["subject_id"], "subject_id"))
        evidence_digests = cast(
            "tuple[EvidenceDigest, ...]", _decode_digests(payload["evidence_digests"], "evidence_digests", "evidence")
        )
        endpoint_digests = cast(
            "tuple[ClaimDigest, ...]",
            _decode_digests(payload["endpoint_claim_digests"], "endpoint_claim_digests", "claim"),
        )
        return Decision(
            id=DecisionId.parse(_expect_uuid(payload["id"], "decision.id")),
            subject_kind=cast("DecisionSubjectKind", subject_kind),
            subject_id=subject_id,
            subject_digest=ContentHash.parse(_expect_label(payload["subject_digest"], "subject_digest")),
            evidence_digests=evidence_digests,
            endpoint_claim_digests=endpoint_digests,
            outcome=cast("DecisionOutcome", _expect_enum(payload["outcome"], DECISION_OUTCOMES, "outcome")),
            decided_at=_expect_text(payload["decided_at"], "decided_at"),
            actor_label=_expect_label(payload["actor_label"], "actor_label"),
            rationale=_expect_text(payload["rationale"], "rationale", prose=True),
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_timestamp", "invalid_decision_timestamp") from exc


def _decode_transformation(payload: dict[str, object]) -> TransformationMap:
    _expect_exact_keys(payload, ("id", "inputs", "outputs", "operation", "decision_id"), "transformation")
    decision_raw = payload["decision_id"]
    try:
        return TransformationMap(
            id=TransformationId.parse(_expect_uuid(payload["id"], "transformation.id")),
            inputs=_expect_evidence_ids(payload["inputs"]),
            outputs=_expect_evidence_ids(payload["outputs"]),
            operation=cast(
                "TransformationOperation",
                _expect_enum(payload["operation"], TRANSFORMATION_OPERATIONS, "operation"),
            ),
            decision_id=None if decision_raw is None else DecisionId.parse(_expect_uuid(decision_raw, "decision_id")),
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_transformation") from exc


def _decode_event(payload: dict[str, object]) -> ProvenanceEvent:
    _expect_exact_keys(
        payload,
        (
            "id",
            "event_kind",
            "subject_kind",
            "subject_id",
            "occurred_at",
            "evidence_ids",
            "transformation_id",
            "decision_id",
        ),
        "event",
    )
    subject_kind = _expect_enum(payload["subject_kind"], PROVENANCE_SUBJECT_KINDS, "subject_kind")
    try:
        subject_id: NoteId | SourceId | ClaimId | RelationId
        if subject_kind == "note":
            subject_id = NoteId.parse(_expect_uuid(payload["subject_id"], "subject_id"))
        elif subject_kind == "claim":
            subject_id = ClaimId.parse(_expect_uuid(payload["subject_id"], "subject_id"))
        elif subject_kind == "relation":
            subject_id = RelationId.parse(_expect_uuid(payload["subject_id"], "subject_id"))
        else:
            subject_id = SourceId(_expect_label(payload["subject_id"], "subject_id"))
        transformation_raw = payload["transformation_id"]
        decision_raw = payload["decision_id"]
        return ProvenanceEvent(
            id=ProvenanceEventId.parse(_expect_uuid(payload["id"], "event.id")),
            event_kind=cast(
                "ProvenanceEventKind", _expect_enum(payload["event_kind"], PROVENANCE_EVENT_KINDS, "event_kind")
            ),
            subject_kind=cast("ProvenanceSubjectKind", subject_kind),
            subject_id=subject_id,
            occurred_at=_expect_text(payload["occurred_at"], "occurred_at"),
            evidence_ids=_expect_evidence_ids(payload["evidence_ids"]),
            transformation_id=None
            if transformation_raw is None
            else TransformationId.parse(_expect_uuid(transformation_raw, "transformation_id")),
            decision_id=None if decision_raw is None else DecisionId.parse(_expect_uuid(decision_raw, "decision_id")),
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_timestamp", "invalid_event") from exc


def _decode_policy(payload: dict[str, object]) -> Policy:
    _expect_exact_keys(payload, ("key", "preserve_originals", "human_approval_required", "summary"), "policy")
    try:
        return Policy(
            key=_expect_label(payload["key"], "key"),
            preserve_originals=_expect_bool(payload["preserve_originals"], "preserve_originals"),
            human_approval_required=_expect_bool(payload["human_approval_required"], "human_approval_required"),
            summary=_expect_text(payload["summary"], "summary", prose=True),
        )
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", "invalid_policy") from exc


_DECODERS: dict[str, Callable[[dict[str, object]], TypedRecord]] = {
    "source": _decode_source,
    "evidence": _decode_evidence,
    "claim": _decode_claim,
    "relation": _decode_relation,
    "decision": _decode_decision,
    "transformation": _decode_transformation,
    "event": _decode_event,
    "policy": _decode_policy,
}


def _legacy_view(
    path: VaultRelativePath, payload: dict[str, object], raw_text: str, raw_digest: ContentHash
) -> LegacyView:
    parts = path.parts
    proposed: tuple[tuple[str, str], ...]
    missing: tuple[str, ...]
    record_type: str
    if path.value == ".knowledge/policy.json":
        proposed = (
            ("human_approval_required", str(payload.get("approval") == "human-required").lower()),
            ("key", str(payload.get("policy", ""))),
            ("preserve_originals", "true"),
            ("summary", str(payload.get("summary", ""))),
        )
        missing = ("schema_v2_envelope",)
        record_type = "policy"
    elif len(parts) == 3 and parts[0] == ".knowledge" and parts[1] == "sources":
        source_id = str(payload.get("source_id", ""))
        digest = str(payload.get("digest", ""))
        locators = payload.get("locator_mapping")
        if not source_id or not source_id.startswith("src-") or not isinstance(locators, list):
            raise _Refusal("invalid_knowledge_record", "unknown_legacy_shape")
        if (
            len(source_id) > 128
            or not source_id.isascii()
            or any(char not in "-0123456789abcdefghijklmnopqrstuvwxyz" for char in source_id)
        ):
            raise _Refusal("invalid_knowledge_record", "invalid_legacy_source_id")
        proposed = (
            ("archive_path", str(payload.get("archive_path", ""))),
            ("content_hash", digest.removeprefix("sha256:")),
            ("locator_count", str(len(locators))),
            ("media_type", str(payload.get("media_type", ""))),
            ("source_id", source_id),
        )
        missing = ("attribution", "evidence_id", "observed_at", "source_uuid_namespace")
        record_type = "source"
    elif len(parts) == 3 and parts[0] == ".knowledge" and parts[1] == "relations":
        if not payload.get("from_note_id") or not payload.get("to_note_id") or not payload.get("relation"):
            raise _Refusal("invalid_knowledge_record", "unknown_legacy_shape")
        proposed = (
            ("from_note_id", str(payload["from_note_id"])),
            ("relation", str(payload["relation"])),
            ("to_note_id", str(payload["to_note_id"])),
        )
        missing = ("decision_id", "evidence_ids", "publication", "relation_id_uuid", "status")
        record_type = "relation"
    elif len(parts) == 3 and parts[0] == ".knowledge" and parts[1] == "decisions":
        if not payload.get("decision_id") or not payload.get("subject"):
            raise _Refusal("invalid_knowledge_record", "unknown_legacy_shape")
        proposed = (
            ("actor_label", str(payload.get("approved_by", ""))),
            ("decision", str(payload.get("decision", ""))),
            ("subject", str(payload.get("subject", ""))),
        )
        missing = ("decision_id_uuid", "evidence_digests", "publication", "subject_digest")
        record_type = "decision"
    else:
        raise _Refusal("invalid_knowledge_record", "unknown_legacy_shape")
    mapped = {key for key, _value in proposed}
    retained = tuple(sorted(key for key in payload if key not in mapped and key != "schema_version"))
    return LegacyView(
        path=path,
        record_type=record_type,
        raw_text=raw_text,
        raw_digest=raw_digest,
        proposed=proposed,
        missing=missing,
        retained=retained,
    )


def _expected_path(record: TypedRecord) -> VaultRelativePath:
    record_type = record_type_of(record)
    if isinstance(record, Policy):
        return VaultRelativePath(".knowledge/policy.json")
    identifier = str(record.ref.id) if isinstance(record, Source) else str(record.id)
    return VaultRelativePath(f".knowledge/{_RECORD_DIRECTORIES[record_type]}/{identifier}.json")


def decode_record(path: VaultRelativePath, raw: bytes) -> RecordOutcome:
    """Decode one record without writing; never raises for malformed input."""

    try:
        payload = _parse_envelope(raw)
        raw_text = raw.decode("utf-8", errors="strict")
        schema_version = payload.get("schema_version")
        if schema_version == LEGACY_SCHEMA_VERSION:
            return _legacy_view(path, payload, raw_text, ContentHash.of_bytes(raw))
        if schema_version != KNOWLEDGE_SCHEMA_VERSION:
            raise _Refusal("unsupported_knowledge_schema", "unsupported_schema_version")
        _expect_exact_keys(payload, ("schema_version", "record_type", "record"), "envelope")
        record_type = _expect_enum(
            payload["record_type"], RECORD_TYPES, "record_type", code="unsupported_knowledge_schema"
        )
        record_payload = _expect_object(payload["record"], "record")
        record = _DECODERS[record_type](record_payload)
        expected = _expected_path(record)
        if expected.value != path.value:
            raise _Refusal("invalid_knowledge_record", "filename_id_mismatch")
        return record
    except _Refusal as refusal:
        return RecordRefusal(path, refusal.code, refusal.detail)
    except (ValueError, TypeError, KeyError) as exc:
        return RecordRefusal(path, "invalid_knowledge_record", type(exc).__name__)


def _encode_source(record: Source) -> dict[str, object]:
    origin: dict[str, object]
    if isinstance(record.origin, VaultPathOrigin):
        origin = {"kind": "vault_path", "path": record.origin.path.value}
    else:
        origin = {"kind": "http_uri", "uri": record.origin.uri}
    return {
        "id": str(record.ref.id),
        "content_hash": record.ref.content_hash.value,
        "media_type": record.ref.media_type,
        "size": record.ref.size,
        "origin": origin,
        "archive_path": record.archive_path.value if record.archive_path is not None else None,
        "attribution": record.attribution,
        "observed_at": record.observed_at,
    }


def _encode_anchor(anchor: SourceAnchor | NoteAnchor) -> dict[str, object]:
    if isinstance(anchor, SourceAnchor):
        return {
            "kind": "source",
            "source_id": str(anchor.source_id),
            "snapshot_hash": anchor.snapshot_hash.value,
            "byte_span": {"start": anchor.byte_span.start, "end": anchor.byte_span.end},
            "section_label": anchor.section_label.label if anchor.section_label is not None else None,
        }
    return {
        "kind": "note",
        "note_id": anchor.note_id.value,
        "node_id": str(anchor.node_id),
        "snapshot_hash": anchor.snapshot_hash.value,
        "span": {
            "start_byte": anchor.span.start_byte,
            "end_byte": anchor.span.end_byte,
            "start_line": anchor.span.start_line,
            "end_line": anchor.span.end_line,
            "start_column": anchor.span.start_column,
            "end_column": anchor.span.end_column,
        },
        "tree_schema_version": anchor.tree_schema_version,
        "parser_version": anchor.parser_version,
        "binding": anchor.binding,
    }


def _encode_temporal(temporal: TemporalContext) -> dict[str, object]:
    return {
        "observed_at": temporal.observed_at,
        "valid_from": temporal.valid_from,
        "valid_until": temporal.valid_until,
        "software": temporal.software,
        "version": temporal.version,
    }


def _encode_publication(publication: Publication) -> dict[str, object]:
    return {
        "state": publication.state,
        "decision_id": publication.decision_id.value if publication.decision_id is not None else None,
    }


def _encode_endpoint(endpoint: NoteEndpoint | ClaimEndpoint) -> dict[str, object]:
    return {"kind": endpoint.kind, "id": endpoint.id.value}


def _encode_record_payload(record: TypedRecord) -> dict[str, object]:
    if isinstance(record, Source):
        return _encode_source(record)
    if isinstance(record, Evidence):
        return {
            "id": record.id.value,
            "anchor": _encode_anchor(record.anchor),
            "excerpt_hash": record.excerpt_hash.value,
            "attachments": [path.value for path in record.attachments],
            "attribution": record.attribution,
            "confidence": record.confidence,
            "temporal": _encode_temporal(record.temporal),
        }
    if isinstance(record, Claim):
        return {
            "id": record.id.value,
            "note_id": record.note_id.value,
            "statement": record.statement,
            "origin": record.origin,
            "epistemic_status": record.epistemic_status,
            "evidence_ids": [item.value for item in record.evidence_ids],
            "temporal": _encode_temporal(record.temporal),
            "publication": _encode_publication(record.publication),
        }
    if isinstance(record, Relation):
        return {
            "id": record.id.value,
            "source": _encode_endpoint(record.source),
            "target": _encode_endpoint(record.target),
            "kind": record.kind,
            "status": record.status,
            "epistemic_status": record.epistemic_status,
            "evidence_ids": [item.value for item in record.evidence_ids],
            "temporal": _encode_temporal(record.temporal),
            "publication": _encode_publication(record.publication),
        }
    if isinstance(record, Decision):
        return {
            "id": record.id.value,
            "subject_kind": record.subject_kind,
            "subject_id": record.subject_id.value,
            "subject_digest": record.subject_digest.value,
            "evidence_digests": [
                {"id": item.id.value, "digest": item.digest.value} for item in record.evidence_digests
            ],
            "endpoint_claim_digests": [
                {"id": item.id.value, "digest": item.digest.value} for item in record.endpoint_claim_digests
            ],
            "outcome": record.outcome,
            "decided_at": record.decided_at,
            "actor_label": record.actor_label,
            "rationale": record.rationale,
        }
    if isinstance(record, TransformationMap):
        return {
            "id": record.id.value,
            "inputs": [item.value for item in record.inputs],
            "outputs": [item.value for item in record.outputs],
            "operation": record.operation,
            "decision_id": record.decision_id.value if record.decision_id is not None else None,
        }
    if isinstance(record, ProvenanceEvent):
        return {
            "id": record.id.value,
            "event_kind": record.event_kind,
            "subject_kind": record.subject_kind,
            "subject_id": str(record.subject_id),
            "occurred_at": record.occurred_at,
            "evidence_ids": [item.value for item in record.evidence_ids],
            "transformation_id": record.transformation_id.value if record.transformation_id is not None else None,
            "decision_id": record.decision_id.value if record.decision_id is not None else None,
        }
    return {
        "key": record.key,
        "preserve_originals": record.preserve_originals,
        "human_approval_required": record.human_approval_required,
        "summary": record.summary,
    }


def encode_record(record: TypedRecord) -> str:
    envelope = {
        "schema_version": KNOWLEDGE_SCHEMA_VERSION,
        "record_type": record_type_of(record),
        "record": _encode_record_payload(record),
    }
    return _pretty_json(envelope)


def subject_digest(record_type: RecordType, record: TypedRecord) -> ContentHash:
    """Hash the canonical envelope with publication omitted."""

    if record_type_of(record) != record_type:
        raise ValueError("record type does not match the value")
    payload = _encode_record_payload(record)
    payload.pop("publication", None)
    envelope = {"schema_version": KNOWLEDGE_SCHEMA_VERSION, "record_type": record_type, "record": payload}
    return ContentHash(hashlib.sha256(_canonical_json(envelope).encode("utf-8")).hexdigest())


def claim_binding_digest(subject: ContentHash, evidence_digests: tuple[EvidenceDigest, ...]) -> ContentHash:
    ordered = tuple(sorted(evidence_digests, key=lambda item: item.id))
    material = {
        "subject_digest": subject.value,
        "evidence_digests": [{"id": item.id.value, "digest": item.digest.value} for item in ordered],
    }
    return ContentHash(hashlib.sha256(_canonical_json(material).encode("utf-8")).hexdigest())


def _path_has_prefix(path: str, other: str) -> bool:
    return path.startswith(other + "/")


def _parse_interchange_path(value: object, field: str) -> VaultRelativePath:
    text = _expect_label(value, field)
    try:
        return VaultRelativePath(text)
    except ValueError as exc:
        raise _Refusal("invalid_knowledge_record", f"invalid_{field}") from exc


def decode_interchange(raw: bytes) -> Interchange | RecordRefusal:
    """Decode the portable interchange envelope without touching any filesystem."""

    anchor_path = VaultRelativePath("interchange.json")
    try:
        if len(raw) > MAX_INTERCHANGE_BYTES:
            raise _Refusal("knowledge_limit", "interchange_too_large")
        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise _Refusal("invalid_knowledge_record", "invalid_utf8") from exc
        if contains_conflict_markers(text):
            raise _Refusal("knowledge_conflict", "git_conflict_markers")
        _check_depth(text)
        try:
            payload = json.loads(text, object_pairs_hook=_pairs_hook, parse_constant=_reject_constant)
        except _Refusal:
            raise
        except (ValueError, json.JSONDecodeError) as exc:
            raise _Refusal("invalid_knowledge_record", "malformed_json") from exc
        payload = _expect_object(payload, "interchange")
        _reject_surrogates(payload)
        _expect_exact_keys(payload, ("schema_version", "records", "snapshots", "note_paths"), "interchange")
        if payload["schema_version"] != INTERCHANGE_SCHEMA_VERSION:
            raise _Refusal("unsupported_knowledge_schema", "unsupported_interchange_schema")
        records_raw = _expect_list(payload["records"], "records")
        if len(records_raw) > MAX_INTERCHANGE_RECORDS:
            raise _Refusal("knowledge_limit", "too_many_records")
        records: list[InterchangeRecord] = []
        for item in records_raw:
            entry = _expect_object(item, "record_entry")
            _expect_exact_keys(entry, ("path", "raw_text"), "record_entry")
            record_path = _parse_interchange_path(entry["path"], "record_path")
            raw_text = _expect_text(entry["raw_text"], "raw_text", prose=True, allow_empty=False)
            if len(raw_text.encode("utf-8")) > MAX_RECORD_BYTES:
                raise _Refusal("knowledge_limit", "record_too_large")
            records.append(InterchangeRecord(record_path, raw_text))
        snapshots_raw = _expect_list(payload["snapshots"], "snapshots")
        if len(snapshots_raw) > MAX_INTERCHANGE_RECORDS:
            raise _Refusal("knowledge_limit", "too_many_snapshots")
        snapshots: list[InterchangeSnapshot] = []
        for item in snapshots_raw:
            entry = _expect_object(item, "snapshot_entry")
            _expect_exact_keys(entry, ("path", "sha256"), "snapshot_entry")
            snapshots.append(
                InterchangeSnapshot(
                    _parse_interchange_path(entry["path"], "snapshot_path"),
                    ContentHash.parse(_expect_label(entry["sha256"], "snapshot_sha256")),
                )
            )
        note_paths_raw = _expect_list(payload["note_paths"], "note_paths")
        note_paths = tuple(_parse_interchange_path(item, "note_path") for item in note_paths_raw)
        if not records and not snapshots:
            raise _Refusal("invalid_knowledge_record", "empty_interchange")
        _validate_interchange_order(records, snapshots, note_paths)
        return Interchange(tuple(records), tuple(snapshots), note_paths)
    except _Refusal as refusal:
        return RecordRefusal(anchor_path, refusal.code, refusal.detail)
    except (ValueError, TypeError, KeyError) as exc:
        return RecordRefusal(anchor_path, "invalid_knowledge_record", type(exc).__name__)


def _validate_interchange_order(
    records: list[InterchangeRecord],
    snapshots: list[InterchangeSnapshot],
    note_paths: tuple[VaultRelativePath, ...],
) -> None:
    record_paths = [item.path.value for item in records]
    snapshot_paths = [item.path.value for item in snapshots]
    if record_paths != sorted(record_paths):
        raise _Refusal("invalid_knowledge_record", "records_not_sorted")
    if snapshot_paths != sorted(snapshot_paths):
        raise _Refusal("invalid_knowledge_record", "snapshots_not_sorted")
    if list(note_paths) != sorted(note_paths):
        raise _Refusal("invalid_knowledge_record", "note_paths_not_sorted")
    if len(set(record_paths)) != len(record_paths):
        raise _Refusal("invalid_knowledge_record", "duplicate_record_path")
    if len(set(snapshot_paths)) != len(snapshot_paths):
        raise _Refusal("invalid_knowledge_record", "duplicate_snapshot_path")
    all_paths = record_paths + snapshot_paths
    if len(set(all_paths)) != len(all_paths):
        raise _Refusal("invalid_knowledge_record", "overlapping_manifest_path")
    for index, path in enumerate(all_paths):
        for other in all_paths[index + 1 :]:
            if _path_has_prefix(path, other) or _path_has_prefix(other, path):
                raise _Refusal("invalid_knowledge_record", "overlapping_manifest_path")
    snapshot_values = set(snapshot_paths)
    if any(path.value not in snapshot_values for path in note_paths):
        raise _Refusal("invalid_knowledge_record", "note_path_missing_snapshot")
    note_set = set(note_paths)
    expected_notes = tuple(
        VaultRelativePath(path)
        for path in snapshot_paths
        if path.endswith(".md") and not path.startswith(".knowledge/")
    )
    if note_set != set(expected_notes) or len(note_paths) != len(set(note_paths)):
        raise _Refusal("invalid_knowledge_record", "note_paths_do_not_match_snapshots")


def encode_interchange(interchange: Interchange) -> str:
    payload = {
        "schema_version": INTERCHANGE_SCHEMA_VERSION,
        "records": [{"path": item.path.value, "raw_text": item.raw_text} for item in interchange.records],
        "snapshots": [{"path": item.path.value, "sha256": item.sha256.value} for item in interchange.snapshots],
        "note_paths": [item.value for item in interchange.note_paths],
    }
    return _pretty_json(payload)


__all__ = [
    "INTERCHANGE_SCHEMA_VERSION",
    "KNOWLEDGE_SCHEMA_VERSION",
    "LEGACY_SCHEMA_VERSION",
    "MAX_INTERCHANGE_BYTES",
    "MAX_INTERCHANGE_RECORDS",
    "MAX_PROSE_BYTES",
    "MAX_RECORD_BYTES",
    "MAX_RECORD_DEPTH",
    "MAX_RECORD_LIST",
    "RECORD_TYPES",
    "Interchange",
    "InterchangeRecord",
    "InterchangeSnapshot",
    "LegacyView",
    "RecordOutcome",
    "RecordRefusal",
    "RecordType",
    "TypedRecord",
    "claim_binding_digest",
    "contains_conflict_markers",
    "decode_interchange",
    "decode_record",
    "encode_interchange",
    "encode_record",
    "record_type_of",
    "subject_digest",
]
