"""Source, evidence, anchor and lineage values with pure evidence validation.

Evidence never stores an excerpt as its authority. It binds an exact source-byte or
note-structure location to a snapshot digest and an excerpt digest; the original bytes
remain the authority. Validation is pure and takes already-guarded bytes, a derived
``DocumentTree`` and observed attachment hashes. IO and excerpt display policy live at the
application edge.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from knot_base.domain.identity import (
    ContentHash,
    NoteId,
    SourceId,
    StructuralNodeId,
    VaultRelativePath,
)
from knot_base.domain.knowledge import (
    ClaimId,
    DecisionId,
    EvidenceId,
    ProvenanceEventId,
    RelationId,
    TemporalContext,
    TransformationId,
    normalize_utc,
)
from knot_base.domain.limits import MAX_SOURCE_BYTES
from knot_base.domain.records import ByteSpan, SectionLabel, SourceRef
from knot_base.domain.structure import DocumentTree, SourceSpan

EvidenceState = Literal["current", "historical", "stale", "missing", "invalid"]
AnchorBinding = Literal["current", "archive"]
TransformationOperation = Literal["copy", "split", "merge", "rewrite", "archive"]
ProvenanceEventKind = Literal["observed", "imported", "transformed", "reviewed", "superseded"]
ProvenanceSubjectKind = Literal["note", "source", "claim", "relation"]
ExcerptState = Literal["ok", "excerpt_too_large", "not_text", "unavailable", "invalid"]

TRANSFORMATION_OPERATIONS = frozenset({"copy", "split", "merge", "rewrite", "archive"})
PROVENANCE_EVENT_KINDS = frozenset({"observed", "imported", "transformed", "reviewed", "superseded"})
PROVENANCE_SUBJECT_KINDS = frozenset({"note", "source", "claim", "relation"})
MAX_EXCERPT_BYTES = 8 * 1024
_MAX_URI_CHARS = 4096


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonempty text")
    if "\x00" in value:
        raise ValueError(f"{field} contains a control character")
    return value.strip()


def _require_label(value: str, field: str) -> str:
    text = _require_text(value, field)
    if any(char in text for char in "\n\r\t"):
        raise ValueError(f"{field} must be a single-line label")
    return text


def _sorted_unique_evidence(ids: tuple[EvidenceId, ...]) -> tuple[EvidenceId, ...]:
    if not isinstance(ids, tuple) or any(not isinstance(item, EvidenceId) for item in ids):
        raise ValueError("evidence ids must be a tuple of EvidenceId values")
    if ids != tuple(sorted(ids)):
        raise ValueError("evidence ids must be sorted")
    if len({item.value for item in ids}) != len(ids):
        raise ValueError("evidence ids must be unique")
    return ids


def archive_path_for(content_hash: ContentHash) -> VaultRelativePath:
    return VaultRelativePath(f".knowledge/originals/sha256/{content_hash.value}")


@dataclass(frozen=True, slots=True)
class VaultPathOrigin:
    kind: Literal["vault_path"]
    path: VaultRelativePath

    def __post_init__(self) -> None:
        if self.kind != "vault_path":
            raise ValueError("vault path origin kind must be 'vault_path'")


@dataclass(frozen=True, slots=True)
class HttpOrigin:
    kind: Literal["http_uri"]
    uri: str

    def __post_init__(self) -> None:
        if self.kind != "http_uri":
            raise ValueError("HTTP origin kind must be 'http_uri'")
        object.__setattr__(self, "uri", _validate_http_uri(self.uri))


def _validate_http_uri(uri: str) -> str:
    if not isinstance(uri, str) or not uri:
        raise ValueError("source URI must be nonempty text")
    if len(uri) > _MAX_URI_CHARS:
        raise ValueError("source URI is too long")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in uri):
        raise ValueError("source URI contains a control character")
    if " " in uri:
        raise ValueError("source URI contains a space")
    try:
        parts = urlsplit(uri)
    except ValueError as exc:
        raise ValueError("source URI is malformed") from exc
    if parts.scheme.lower() not in {"http", "https"}:
        raise ValueError("source URI must be absolute HTTP(S)")
    if not parts.netloc or parts.hostname is None:
        raise ValueError("source URI must have a host")
    if parts.username is not None or parts.password is not None:
        raise ValueError("source URI must not contain userinfo")
    if parts.query or parts.fragment:
        raise ValueError("source URI must not contain a query or fragment")
    return uri


SourceOrigin = VaultPathOrigin | HttpOrigin


@dataclass(frozen=True, slots=True)
class Source:
    """A staged or external source with an optional content-addressed archive."""

    ref: SourceRef
    origin: SourceOrigin
    archive_path: VaultRelativePath | None
    attribution: str
    observed_at: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.origin, (VaultPathOrigin, HttpOrigin)):
            raise ValueError("source origin must be a typed vault path or HTTP URI")
        if self.archive_path is not None:
            expected = archive_path_for(self.ref.content_hash)
            if self.archive_path.value != expected.value:
                raise ValueError("archive path must match the content-addressed original path")
        object.__setattr__(self, "attribution", _require_label(self.attribution, "source attribution"))
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", normalize_utc(self.observed_at))


@dataclass(frozen=True, slots=True)
class SourceAnchor:
    source_id: SourceId
    snapshot_hash: ContentHash
    byte_span: ByteSpan
    section_label: SectionLabel | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.source_id, str) or not self.source_id:
            raise ValueError("source anchor requires a source id")


@dataclass(frozen=True, slots=True)
class NoteAnchor:
    note_id: NoteId
    node_id: StructuralNodeId
    snapshot_hash: ContentHash
    span: SourceSpan
    tree_schema_version: int
    parser_version: str
    binding: AnchorBinding

    def __post_init__(self) -> None:
        if not str(self.node_id):
            raise ValueError("note anchor requires a structural node id")
        if not isinstance(self.tree_schema_version, int) or isinstance(self.tree_schema_version, bool):
            raise ValueError("note anchor requires an integer tree schema version")
        if self.tree_schema_version <= 0:
            raise ValueError("note anchor tree schema version must be positive")
        if self.binding not in {"current", "archive"}:
            raise ValueError("unknown note anchor binding")
        object.__setattr__(self, "parser_version", _require_label(self.parser_version, "parser version"))


Anchor = SourceAnchor | NoteAnchor


@dataclass(frozen=True, slots=True)
class Evidence:
    id: EvidenceId
    anchor: Anchor
    excerpt_hash: ContentHash
    attribution: str
    temporal: TemporalContext
    attachments: tuple[VaultRelativePath, ...] = ()
    confidence: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.anchor, (SourceAnchor, NoteAnchor)):
            raise ValueError("evidence anchor must be a source or note anchor")
        object.__setattr__(self, "attribution", _require_label(self.attribution, "evidence attribution"))
        if self.confidence is not None:
            if isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float)):
                raise ValueError("evidence confidence must be a finite number")
            value = float(self.confidence)
            if not 0.0 <= value <= 1.0:
                raise ValueError("evidence confidence must be between zero and one")
            object.__setattr__(self, "confidence", value)
        if not isinstance(self.attachments, tuple) or any(
            not isinstance(item, VaultRelativePath) for item in self.attachments
        ):
            raise ValueError("evidence attachments must be vault-relative paths")
        if self.attachments != tuple(sorted(self.attachments)):
            raise ValueError("evidence attachments must be sorted")
        if len({item.value for item in self.attachments}) != len(self.attachments):
            raise ValueError("evidence attachments must be unique")


@dataclass(frozen=True, slots=True)
class TransformationMap:
    id: TransformationId
    inputs: tuple[EvidenceId, ...]
    outputs: tuple[EvidenceId, ...]
    operation: TransformationOperation
    decision_id: DecisionId | None = None

    def __post_init__(self) -> None:
        if self.operation not in TRANSFORMATION_OPERATIONS:
            raise ValueError("unknown transformation operation")
        _sorted_unique_evidence(self.inputs)
        _sorted_unique_evidence(self.outputs)


ProvenanceSubjectId = NoteId | SourceId | ClaimId | RelationId


@dataclass(frozen=True, slots=True)
class ProvenanceEvent:
    id: ProvenanceEventId
    event_kind: ProvenanceEventKind
    subject_kind: ProvenanceSubjectKind
    subject_id: ProvenanceSubjectId
    occurred_at: str
    evidence_ids: tuple[EvidenceId, ...] = ()
    transformation_id: TransformationId | None = None
    decision_id: DecisionId | None = None

    def __post_init__(self) -> None:
        if self.event_kind not in PROVENANCE_EVENT_KINDS:
            raise ValueError("unknown provenance event kind")
        if self.subject_kind not in PROVENANCE_SUBJECT_KINDS:
            raise ValueError("unknown provenance subject kind")
        if self.subject_kind == "note" and not isinstance(self.subject_id, NoteId):
            raise ValueError("a note provenance event requires a note id")
        if self.subject_kind == "claim" and not isinstance(self.subject_id, ClaimId):
            raise ValueError("a claim provenance event requires a claim id")
        if self.subject_kind == "relation" and not isinstance(self.subject_id, RelationId):
            raise ValueError("a relation provenance event requires a relation id")
        if self.subject_kind == "source" and (not isinstance(self.subject_id, str) or not self.subject_id):
            raise ValueError("a source provenance event requires a source id")
        object.__setattr__(self, "occurred_at", normalize_utc(self.occurred_at))
        _sorted_unique_evidence(self.evidence_ids)


@dataclass(frozen=True, slots=True)
class EvidenceCheck:
    state: EvidenceState
    reason: str
    structurally_validated: bool = False


@dataclass(frozen=True, slots=True)
class Excerpt:
    state: ExcerptState
    text: str | None
    byte_length: int


def _span_of(anchor: Anchor) -> tuple[int, int]:
    if isinstance(anchor, SourceAnchor):
        return anchor.byte_span.start, anchor.byte_span.end
    return anchor.span.start_byte, anchor.span.end_byte


def _check_attachments(
    evidence: Evidence,
    tree: DocumentTree | None,
    attachment_hashes: Mapping[VaultRelativePath, ContentHash | None],
) -> EvidenceCheck | None:
    expected = {item.path.value: item.content_hash for item in tree.asset_hashes} if tree is not None else {}
    for path in evidence.attachments:
        actual = attachment_hashes.get(path)
        if actual is None:
            return EvidenceCheck("missing", "missing_attachment")
        wanted = expected.get(path.value)
        if wanted is not None and actual != wanted:
            return EvidenceCheck("invalid", "attachment_digest_mismatch")
    return None


def validate_evidence(
    evidence: Evidence,
    raw: bytes | None,
    tree: DocumentTree | None,
    attachment_hashes: Mapping[VaultRelativePath, ContentHash | None],
) -> EvidenceCheck:
    """Validate one evidence anchor against guarded bytes and derived structure.

    A byte, coordinate or digest mismatch is ``invalid``. A live snapshot or parser/tree
    version mismatch is ``stale``. Absent required bytes, trees or attachments are
    ``missing``. An archive-bound anchor that verifies is ``historical``.
    """

    if raw is None:
        return EvidenceCheck("missing", "missing_raw")
    if len(raw) > MAX_SOURCE_BYTES:
        return EvidenceCheck("invalid", "raw_too_large")
    attachment_failure = _check_attachments(evidence, tree, attachment_hashes)
    start, end = _span_of(evidence.anchor)
    if start < 0 or end <= start or end > len(raw):
        return EvidenceCheck("invalid", "span_out_of_bounds")
    observed = ContentHash.of_bytes(raw)
    anchor = evidence.anchor

    if isinstance(anchor, SourceAnchor):
        if observed != anchor.snapshot_hash:
            return EvidenceCheck("stale", "source_snapshot_mismatch")
        if ContentHash.of_bytes(raw[start:end]) != evidence.excerpt_hash:
            return EvidenceCheck("invalid", "excerpt_digest_mismatch")
        return attachment_failure or EvidenceCheck("current", "ok", structurally_validated=False)

    if observed != anchor.snapshot_hash:
        return EvidenceCheck("stale", "note_snapshot_mismatch")
    if tree is None:
        if anchor.binding == "archive":
            if ContentHash.of_bytes(raw[start:end]) != evidence.excerpt_hash:
                return EvidenceCheck("invalid", "excerpt_digest_mismatch")
            return attachment_failure or EvidenceCheck(
                "historical", "archive_without_tree", structurally_validated=False
            )
        return EvidenceCheck("missing", "missing_tree")
    if tree.note_id != anchor.note_id:
        return EvidenceCheck("invalid", "wrong_note")
    if tree.schema_version != anchor.tree_schema_version or tree.parser_version != anchor.parser_version:
        return EvidenceCheck("stale", "tree_version_mismatch")
    if tree.raw_hash != anchor.snapshot_hash:
        return EvidenceCheck("stale", "note_snapshot_mismatch")
    try:
        node = tree.node(anchor.node_id)
    except KeyError:
        return EvidenceCheck("stale", "node_missing")
    if start < node.span.start_byte or end > node.span.end_byte:
        return EvidenceCheck("invalid", "span_outside_node")
    if ContentHash.of_bytes(raw[start:end]) != evidence.excerpt_hash:
        return EvidenceCheck("invalid", "excerpt_digest_mismatch")
    if attachment_failure is not None:
        return attachment_failure
    if anchor.binding == "archive":
        return EvidenceCheck("historical", "ok", structurally_validated=True)
    return EvidenceCheck("current", "ok", structurally_validated=True)


def render_excerpt(evidence: Evidence, raw: bytes | None, *, max_bytes: int = MAX_EXCERPT_BYTES) -> Excerpt:
    """Return inert excerpt text only when explicitly requested by the caller."""

    if raw is None:
        return Excerpt("unavailable", None, 0)
    start, end = _span_of(evidence.anchor)
    if start < 0 or end <= start or end > len(raw):
        return Excerpt("invalid", None, 0)
    length = end - start
    if length > max_bytes:
        return Excerpt("excerpt_too_large", None, length)
    try:
        text = raw[start:end].decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return Excerpt("not_text", None, length)
    return Excerpt("ok", text, length)


__all__ = [
    "MAX_EXCERPT_BYTES",
    "PROVENANCE_EVENT_KINDS",
    "PROVENANCE_SUBJECT_KINDS",
    "TRANSFORMATION_OPERATIONS",
    "Anchor",
    "AnchorBinding",
    "Evidence",
    "EvidenceCheck",
    "EvidenceState",
    "Excerpt",
    "ExcerptState",
    "HttpOrigin",
    "NoteAnchor",
    "ProvenanceEvent",
    "ProvenanceEventKind",
    "ProvenanceSubjectId",
    "ProvenanceSubjectKind",
    "Source",
    "SourceAnchor",
    "SourceOrigin",
    "TransformationMap",
    "TransformationOperation",
    "VaultPathOrigin",
    "archive_path_for",
    "render_excerpt",
    "validate_evidence",
]
