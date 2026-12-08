"""Typed, inert compilation values for the knowledge compiler.

Compilation is a proposal workflow: it freezes one canonical subject, records exact
source spans/bytes and produces reviewable drafts. Nothing here can write canonical
content, mint approval, execute source text or assert that generated prose is verified.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from knot_base.domain.changes import ChangeSet, CheckoutBinding, ProposalVersion
from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.identity import (
    ContentHash,
    NoteId,
    ProposalId,
    Revision,
    SourceId,
    StructuralNodeId,
    VaultRelativePath,
)
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.results import Issue
from knot_base.domain.retrieval_index import VerifiedCitation
from knot_base.domain.sources import ImportCoverage
from knot_base.domain.structure import DocumentTree, SourceSpan

COMPILATION_SCHEMA_VERSION = 1
COMPILER_VERSION = "compiler-v1"
COVERAGE_SCHEMA_VERSION = 1
DRAFT_SCHEMA_VERSION = 2
SUPPORTED_DRAFT_SCHEMA_VERSIONS = frozenset({1, 2})
TOPIC_TEXT_LIMIT = 320

IdentityMode = Literal["continue", "archive"]
CompilationAction = Literal["CREATE", "ENRICH", "LINK", "RECONCILE", "SKIP"]
ConfidenceBasis = Literal["exact_alias", "grounded_hit", "unresolved"]
GroundedStatus = Literal["grounded", "empty", "partial", "stale", "unavailable"]
Disposition = Literal["retained", "relocated", "quoted", "synthesized", "omitted_with_reason", "unresolved"]
CoverageStatus = Literal["verified_bytes", "needs_review", "blocked"]
OriginKind = Literal["original_evidence", "source_author_opinion", "generated_summary", "inferred_relationship"]
PieceKind = Literal["copy", "generated", "patch"]
NoteRole = Literal["overview", "concept", "method", "reference"]
DraftStatus = Literal["draft", "blocked", "no_changes"]
LinkStatus = Literal["resolved", "pending", "blocked"]

ACTIONS = frozenset({"CREATE", "ENRICH", "LINK", "RECONCILE", "SKIP"})
CONFIDENCE_BASES = frozenset({"exact_alias", "grounded_hit", "unresolved"})
GROUNDED_STATUSES = frozenset({"grounded", "empty", "partial", "stale", "unavailable"})
DISPOSITIONS = frozenset({"retained", "relocated", "quoted", "synthesized", "omitted_with_reason", "unresolved"})
COVERAGE_STATUSES = frozenset({"verified_bytes", "needs_review", "blocked"})
ORIGINS = frozenset({"original_evidence", "source_author_opinion", "generated_summary", "inferred_relationship"})
NOTE_ROLES = frozenset({"overview", "concept", "method", "reference"})
PROTECTED_KINDS = frozenset({"table", "code", "formula", "image", "diagram", "callout", "math"})
SUBSTANCE_KINDS = frozenset(
    {"paragraph", "table", "code", "formula", "image", "diagram", "callout", "list", "quote", "citation"}
)

MAX_SUBJECT_BYTES = 2 * 1024 * 1024
MAX_ELEMENTS = 4096
MAX_ASSETS = 64
MAX_TOTAL_ASSET_BYTES = 32 * 1024 * 1024
MAX_TOPIC_GROUPS = 64
MAX_NEW_NOTES = 8
MAX_RETRIEVAL_CALLS = 24
MAX_CHANGED_NOTES = 32
MAX_PATCHES = 256
MAX_REPORT_BYTES = 8 * 1024 * 1024
MAX_INFERENCE_REQUESTS = 4
MAX_INFERENCE_INPUT_BYTES = 8 * 1024
MAX_INFERENCE_OUTPUT_TOKENS = 1024
MAX_INFERENCE_OUTPUT_BYTES = 4096


def canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def digest_payload(prefix: bytes, value: object) -> ContentHash:
    return ContentHash(hashlib.sha256(prefix + canonical_json(value).encode("ascii")).hexdigest())


@dataclass(frozen=True, slots=True)
class ExistingArticle:
    note_id: NoteId
    identity_mode: IdentityMode = "continue"

    def __post_init__(self) -> None:
        if self.identity_mode not in {"continue", "archive"}:
            raise ValueError("unknown identity mode")


@dataclass(frozen=True, slots=True)
class StagedSource:
    source_id: SourceId

    def __post_init__(self) -> None:
        if not str(self.source_id).strip():
            raise ValueError("source id is required")


type CompilationInput = ExistingArticle | StagedSource


@dataclass(frozen=True, slots=True)
class CompilationLimits:
    max_subject_bytes: int = MAX_SUBJECT_BYTES
    max_elements: int = MAX_ELEMENTS
    max_assets: int = MAX_ASSETS
    max_total_asset_bytes: int = MAX_TOTAL_ASSET_BYTES
    max_topic_groups: int = MAX_TOPIC_GROUPS
    max_new_notes: int = MAX_NEW_NOTES
    max_retrieval_calls: int = MAX_RETRIEVAL_CALLS
    max_changed_notes: int = MAX_CHANGED_NOTES
    max_patches: int = MAX_PATCHES

    def __post_init__(self) -> None:
        for name, value, upper in (
            ("max_subject_bytes", self.max_subject_bytes, MAX_SUBJECT_BYTES),
            ("max_elements", self.max_elements, MAX_ELEMENTS),
            ("max_assets", self.max_assets, MAX_ASSETS),
            ("max_total_asset_bytes", self.max_total_asset_bytes, MAX_TOTAL_ASSET_BYTES),
            ("max_topic_groups", self.max_topic_groups, MAX_TOPIC_GROUPS),
            ("max_new_notes", self.max_new_notes, MAX_NEW_NOTES),
            ("max_retrieval_calls", self.max_retrieval_calls, MAX_RETRIEVAL_CALLS),
            ("max_changed_notes", self.max_changed_notes, MAX_CHANGED_NOTES),
            ("max_patches", self.max_patches, MAX_PATCHES),
        ):
            if type(value) is not int or value <= 0 or value > upper:
                raise ValueError(f"{name} is out of range")


@dataclass(frozen=True, slots=True)
class SnapshotKey:
    value: ContentHash

    def __str__(self) -> str:
        return self.value.value


@dataclass(frozen=True, slots=True)
class FrozenElement:
    """One exact source interval; nested elements never change the byte partition."""

    source_ref: str
    source_hash: ContentHash
    note_id: NoteId | None
    source_id: SourceId | None
    node_id: StructuralNodeId | None
    parent_ordinal: int | None
    ordinal: int
    kind: str
    span: SourceSpan
    element_hash: ContentHash

    def __post_init__(self) -> None:
        if not self.source_ref:
            raise ValueError("frozen element requires a source reference")
        if self.span.end_byte <= self.span.start_byte:
            raise ValueError("frozen element requires a nonempty span")
        if self.ordinal < 0:
            raise ValueError("frozen element ordinal must be nonnegative")
        if self.parent_ordinal is not None and self.parent_ordinal < 0:
            raise ValueError("parent ordinal must be nonnegative")
        if not self.kind.strip():
            raise ValueError("frozen element kind is required")
        if (self.note_id is None) == (self.source_id is None):
            raise ValueError("a frozen element belongs to exactly one identity namespace")

    @property
    def protected(self) -> bool:
        return self.kind in PROTECTED_KINDS


@dataclass(frozen=True, slots=True)
class AssetExpectation:
    path: VaultRelativePath
    content_hash: ContentHash | None
    size: int
    verified: bool
    opaque: bool
    source_ref: str
    diagnostic: str | None = None

    def __post_init__(self) -> None:
        if self.size < 0:
            raise ValueError("asset size must be nonnegative")
        if self.verified and self.content_hash is None:
            raise ValueError("a verified asset requires a content hash")
        if self.diagnostic is not None and not self.diagnostic.strip():
            raise ValueError("asset diagnostic must be nonempty")


@dataclass(frozen=True, slots=True)
class CompilationSnapshot:
    schema_version: int
    input: CompilationInput
    subject_ref: str
    note_id: NoteId | None
    source_id: SourceId | None
    path: VaultRelativePath | None
    title: str
    aliases: tuple[str, ...]
    raw: bytes
    raw_hash: ContentHash
    revision: Revision
    retrieval_generation: str
    git_head: str
    checkout_binding: CheckoutBinding
    policy_digest: ContentHash
    parser_version: str
    importer_version: str
    elements: tuple[FrozenElement, ...]
    assets: tuple[AssetExpectation, ...]
    document: MarkdownDocument
    tree: DocumentTree | None
    import_coverage: ImportCoverage | None
    inventory_paths: tuple[VaultRelativePath, ...]
    diagnostics: tuple[Diagnostic, ...]
    complete: bool
    key: SnapshotKey
    known_notes: tuple[tuple[NoteId, VaultRelativePath, str, tuple[str, ...], ContentHash], ...] = ()

    def __post_init__(self) -> None:
        if self.schema_version != COMPILATION_SCHEMA_VERSION:
            raise ValueError("unsupported compilation schema version")
        if not self.git_head:
            raise ValueError("compilation snapshot requires a git head")
        if not self.retrieval_generation:
            raise ValueError("compilation snapshot requires a retrieval generation")
        if self.raw_hash != ContentHash.of_bytes(self.raw):
            raise ValueError("compilation snapshot bytes do not match their hash")
        if len(self.raw) > MAX_SUBJECT_BYTES:
            raise ValueError("compilation subject is too large")
        if (self.note_id is None) == (self.source_id is None):
            raise ValueError("a snapshot belongs to exactly one identity namespace")
        if self.note_id is not None and self.path is None:
            raise ValueError("canonical notes require their vault-relative path")
        if self.elements and any(element.ordinal >= len(self.elements) for element in self.elements):
            raise ValueError("frozen element ordinals must index the element list")

    def element(self, ordinal: int) -> FrozenElement:
        if not 0 <= ordinal < len(self.elements):
            raise KeyError(ordinal)
        return self.elements[ordinal]

    def top_level(self) -> tuple[FrozenElement, ...]:
        return tuple(element for element in self.elements if element.parent_ordinal is None)

    def slice(self, element: FrozenElement) -> bytes:
        return self.raw[element.span.start_byte : element.span.end_byte]


@dataclass(frozen=True, slots=True)
class TopicGroup:
    key: str
    heading_path: tuple[str, ...]
    ordinals: tuple[int, ...]
    kind: str
    text: str
    protected: bool
    substantive: bool

    def __post_init__(self) -> None:
        if not self.key.strip() or not self.ordinals:
            raise ValueError("topic groups require a key and members")
        if any(not heading.strip() for heading in self.heading_path):
            raise ValueError("topic heading entries must be nonempty")
        if len(self.text.encode("utf-8")) > TOPIC_TEXT_LIMIT * 4:
            raise ValueError("topic text is too large")


@dataclass(frozen=True, slots=True)
class GroundedTopic:
    group: TopicGroup
    query: str
    revision: Revision
    generation: str
    citations: tuple[VerifiedCitation, ...] = ()
    self_hits: int = 0
    status: GroundedStatus = "empty"
    confidence: ConfidenceBasis = "unresolved"
    partial: bool = False
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in GROUNDED_STATUSES:
            raise ValueError("unknown grounded status")
        if self.confidence not in CONFIDENCE_BASES:
            raise ValueError("unknown confidence basis")
        if self.self_hits < 0:
            raise ValueError("self hit count must be nonnegative")
        if self.status == "stale" and not self.diagnostics:
            raise ValueError("a stale grounding requires a diagnostic")


@dataclass(frozen=True, slots=True)
class ExtractedCandidate:
    key: str
    topic_key: str
    headline: str
    origin: OriginKind
    explicit: bool
    evidence_keys: tuple[str, ...]
    comparator: str | None = None
    temporal: str | None = None

    def __post_init__(self) -> None:
        if not self.key.strip() or not self.headline.strip() or not self.topic_key.strip():
            raise ValueError("extracted candidates require stable identifiers")
        if self.origin not in ORIGINS:
            raise ValueError("unknown candidate origin")


@dataclass(frozen=True, slots=True)
class TopicDecision:
    action: CompilationAction
    topic_key: str
    subject_key: str
    reason: str
    source_ordinals: tuple[int, ...]
    evidence_ids: tuple[str, ...] = ()
    target_note_id: NoteId | None = None
    target_slot: str | None = None
    origin: OriginKind = "original_evidence"
    explicit: bool = True
    status: Literal["proposed", "blocked", "skipped"] = "proposed"
    comparator: str | None = None
    temporal: str | None = None

    def __post_init__(self) -> None:
        if self.action not in ACTIONS:
            raise ValueError("unknown compilation action")
        if not self.topic_key.strip() or not self.subject_key.strip() or not self.reason.strip():
            raise ValueError("decisions require stable keys and a reason")
        if not self.source_ordinals:
            raise ValueError("a decision requires source elements")
        if self.origin not in ORIGINS:
            raise ValueError("unknown decision origin")
        if self.action == "CREATE" and self.target_note_id is not None:
            raise ValueError("a new note cannot already have a canonical id")
        if self.action == "ENRICH" and self.target_note_id is None:
            raise ValueError("enrichment requires an existing target note")
        if self.action == "LINK" and self.target_note_id is None:
            raise ValueError("link decisions require a target note")


@dataclass(frozen=True, slots=True)
class InferenceProfile:
    """Reviewed optional provider profile; configuration alone never authorizes a send."""

    name: Literal["openai-local", "deepseek"]
    base_origin: str
    model: str
    model_revision: str
    max_input_bytes: int = MAX_INFERENCE_INPUT_BYTES
    max_output_tokens: int = MAX_INFERENCE_OUTPUT_TOKENS
    credential_env: str | None = None
    max_requests: int = 2
    max_cost_micros: int = 0
    cost_micros_per_request: int = 0
    cost_micros_per_output_token: int = 0

    def __post_init__(self) -> None:
        if self.name not in {"openai-local", "deepseek"}:
            raise ValueError("unknown inference backend")
        if not self.base_origin.startswith(("http://", "https://")):
            raise ValueError("inference origin must be HTTP or HTTPS")
        if not self.model.strip() or not self.model_revision.strip():
            raise ValueError("inference model and revision are required")
        if not 1 <= self.max_input_bytes <= MAX_INFERENCE_INPUT_BYTES:
            raise ValueError("inference input limit is out of range")
        if not 1 <= self.max_output_tokens <= MAX_INFERENCE_OUTPUT_TOKENS:
            raise ValueError("inference output limit is out of range")
        if not 1 <= self.max_requests <= MAX_INFERENCE_REQUESTS:
            raise ValueError("inference request limit is out of range")
        if self.max_cost_micros < 0:
            raise ValueError("inference cost ceiling must be nonnegative")
        if self.cost_micros_per_request < 0 or self.cost_micros_per_output_token < 0:
            raise ValueError("inference cost rates must be nonnegative")
        if self.name == "deepseek" and (
            self.max_cost_micros <= 0 or self.cost_micros_per_request + self.cost_micros_per_output_token <= 0
        ):
            raise ValueError("remote inference requires an enforceable cost reservation")
        if self.credential_env is not None and (
            not self.credential_env or not all(char.isalnum() or char == "_" for char in self.credential_env)
        ):
            raise ValueError("credential environment name is invalid")


@dataclass(frozen=True, slots=True)
class InferenceBudget:
    max_requests: int = MAX_INFERENCE_REQUESTS
    max_input_bytes: int = MAX_INFERENCE_INPUT_BYTES
    max_output_tokens: int = MAX_INFERENCE_OUTPUT_TOKENS
    max_cost_micros: int = 0

    def __post_init__(self) -> None:
        if not 1 <= self.max_requests <= MAX_INFERENCE_REQUESTS:
            raise ValueError("inference request budget is out of range")
        if not 1 <= self.max_input_bytes <= MAX_INFERENCE_INPUT_BYTES:
            raise ValueError("inference input budget is out of range")
        if not 1 <= self.max_output_tokens <= MAX_INFERENCE_OUTPUT_TOKENS:
            raise ValueError("inference output budget is out of range")
        if self.max_cost_micros < 0:
            raise ValueError("inference cost budget must be nonnegative")


@dataclass(frozen=True, slots=True)
class InferenceAttempt:
    ordinal: int
    digest: ContentHash
    body: bytes
    source_refs: tuple[str, ...]
    redaction_count: int
    max_output_tokens: int
    cost_micros: int = 0

    def __post_init__(self) -> None:
        if self.ordinal not in {1, 2}:
            raise ValueError("inference attempt ordinal must be one or two")
        if not self.body:
            raise ValueError("inference attempts require a prepared body")
        if len(self.body) > MAX_INFERENCE_INPUT_BYTES:
            raise ValueError("prepared inference body is too large")
        if self.redaction_count < 0:
            raise ValueError("redaction count must be nonnegative")
        if self.cost_micros < 0:
            raise ValueError("inference attempt cost must be nonnegative")


@dataclass(frozen=True, slots=True)
class InferencePreview:
    profile: str
    model: str
    model_revision: str
    endpoint: str
    attempts: tuple[InferenceAttempt, ...]
    budget: InferenceBudget

    def __post_init__(self) -> None:
        if not self.profile.strip() or not self.model.strip() or not self.model_revision.strip():
            raise ValueError("inference preview requires a reviewed profile and model revision")
        if not self.endpoint.startswith(("http://127.0.0.1", "http://localhost", "https://")):
            raise ValueError("inference endpoint must be loopback or explicit HTTPS")
        if len(self.attempts) > self.budget.max_requests:
            raise ValueError("inference preview exceeds its request budget")
        if len({attempt.digest for attempt in self.attempts}) != len(self.attempts):
            raise ValueError("inference attempt digests must be unique")

    @property
    def digests(self) -> tuple[ContentHash, ...]:
        return tuple(attempt.digest for attempt in self.attempts)


@dataclass(frozen=True, slots=True)
class Suggestion:
    kind: Literal["action", "link", "claim_annotation", "role"]
    topic_key: str
    text: str = ""
    action: CompilationAction | None = None
    role: NoteRole | None = None
    evidence_keys: tuple[str, ...] = ()
    confidence: float = 0.0

    def __post_init__(self) -> None:
        if self.kind not in {"action", "link", "claim_annotation", "role"}:
            raise ValueError("unknown suggestion kind")
        if not self.topic_key.strip():
            raise ValueError("suggestions require a topic key")
        if self.kind == "action" and self.action is None:
            raise ValueError("action suggestions require an action")
        if self.kind == "role" and self.role is None:
            raise ValueError("role suggestions require a role")
        if self.action is not None and self.action not in ACTIONS:
            raise ValueError("unknown suggested action")
        if self.role is not None and self.role not in NOTE_ROLES:
            raise ValueError("unknown suggested role")
        if not -1.0 <= self.confidence <= 1.0:
            raise ValueError("suggestion confidence is out of range")


@dataclass(frozen=True, slots=True)
class OutputPiece:
    origin_ordinals: tuple[int, ...]
    start_byte: int
    end_byte: int
    kind: PieceKind
    element_hash: ContentHash | None = None

    def __post_init__(self) -> None:
        if self.start_byte < 0 or self.end_byte <= self.start_byte:
            raise ValueError("output piece span must be a nonempty interval")
        if self.kind not in {"copy", "generated", "patch"}:
            raise ValueError("unknown output piece kind")
        if self.kind == "copy" and (not self.origin_ordinals or self.element_hash is None):
            raise ValueError("copied pieces require source elements and their hash")


@dataclass(frozen=True, slots=True)
class OutputNote:
    note_id: NoteId
    path: VaultRelativePath
    role: NoteRole
    raw: bytes
    created: bool
    source_note_id: NoteId | None
    pieces: tuple[OutputPiece, ...] = ()
    slot: str | None = None

    def __post_init__(self) -> None:
        if self.role not in NOTE_ROLES:
            raise ValueError("unknown output note role")
        if self.created and self.source_note_id is not None:
            raise ValueError("a created note cannot claim an existing source identity")
        if not self.created and self.source_note_id != self.note_id:
            raise ValueError("a continued note keeps its canonical identity")

    def slice(self, piece: OutputPiece) -> bytes:
        return self.raw[piece.start_byte : piece.end_byte]


@dataclass(frozen=True, slots=True)
class LinkMigration:
    old_note_id: NoteId
    old_path: VaultRelativePath
    old_anchor: str | None
    new_note_id: NoteId | None
    new_path: VaultRelativePath
    new_anchor: str | None
    inbound_site: str
    status: LinkStatus

    def __post_init__(self) -> None:
        if self.status not in {"resolved", "pending", "blocked"}:
            raise ValueError("unknown link migration status")
        if self.status == "resolved" and self.new_note_id is None:
            raise ValueError("a resolved migration requires a target identity")


@dataclass(frozen=True, slots=True)
class RenderDraft:
    snapshot_key: SnapshotKey
    outputs: tuple[OutputNote, ...]
    assets: tuple[AssetExpectation, ...]
    link_migrations: tuple[LinkMigration, ...]
    diagnostics: tuple[str, ...] = ()
    no_change: bool = False
    blocked: bool = False
    archive: OutputNote | None = None

    def __post_init__(self) -> None:
        if not self.outputs:
            raise ValueError("a render draft requires at least one output note")
        paths = [note.path.value.casefold() for note in self.outputs]
        if len(paths) != len(set(paths)):
            raise ValueError("output note paths must be unique")
        ids = [note.note_id for note in self.outputs]
        if len(ids) != len(set(ids)):
            raise ValueError("output note identities must be unique")
        if len(self.outputs) > MAX_CHANGED_NOTES:
            raise ValueError("too many changed notes in one draft")


@dataclass(frozen=True, slots=True)
class LineageDestination:
    note_id: NoteId
    path: VaultRelativePath
    start_byte: int
    end_byte: int
    role: NoteRole
    element_hash: ContentHash | None

    def __post_init__(self) -> None:
        if self.start_byte < 0 or self.end_byte <= self.start_byte:
            raise ValueError("lineage destination span must be a nonempty interval")
        if self.role not in NOTE_ROLES:
            raise ValueError("unknown lineage destination role")


@dataclass(frozen=True, slots=True)
class LineageRow:
    source_ref: str
    source_hash: ContentHash
    note_id: NoteId | None
    source_id: SourceId | None
    node_id: StructuralNodeId | None
    span: SourceSpan
    kind: str
    element_hash: ContentHash | None
    disposition: Disposition
    destinations: tuple[LineageDestination, ...] = ()
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.disposition not in DISPOSITIONS:
            raise ValueError("unknown lineage disposition")
        if self.disposition in {"retained", "relocated", "quoted"} and not self.destinations:
            raise ValueError("preserved lineage requires a destination")
        if self.disposition == "omitted_with_reason" and not (self.reason and self.reason.strip()):
            raise ValueError("omitted lineage requires a reason")
        if self.disposition in {"retained", "relocated", "quoted"} and self.reason is not None:
            raise ValueError("preserved lineage must not carry an omission reason")


@dataclass(frozen=True, slots=True)
class CoverageCounters:
    elements: int = 0
    retained: int = 0
    relocated: int = 0
    quoted: int = 0
    synthesized: int = 0
    omitted: int = 0
    unresolved: int = 0
    protected_bytes: int = 0
    verified_bytes: int = 0
    total_bytes: int = 0

    def __post_init__(self) -> None:
        if any(
            value < 0
            for value in (
                self.elements,
                self.retained,
                self.relocated,
                self.quoted,
                self.synthesized,
                self.omitted,
                self.unresolved,
                self.protected_bytes,
                self.verified_bytes,
                self.total_bytes,
            )
        ):
            raise ValueError("coverage counters must be nonnegative")
        if self.verified_bytes > self.total_bytes or self.protected_bytes > self.total_bytes:
            raise ValueError("coverage byte counts cannot exceed the source")


@dataclass(frozen=True, slots=True)
class CoverageReport:
    schema_version: int
    snapshot_key: SnapshotKey
    rows: tuple[LineageRow, ...]
    counters: CoverageCounters
    status: CoverageStatus
    issues: tuple[Issue, ...] = ()
    report_hash: ContentHash | None = None

    def __post_init__(self) -> None:
        if self.schema_version != COVERAGE_SCHEMA_VERSION:
            raise ValueError("unsupported coverage schema version")
        if self.status not in COVERAGE_STATUSES:
            raise ValueError("unknown coverage status")
        if self.status == "verified_bytes" and any(
            row.disposition in {"unresolved", "synthesized"} for row in self.rows
        ):
            raise ValueError("verified byte coverage cannot contain unresolved or synthesized rows")
        if self.status == "verified_bytes" and any(row.disposition == "omitted_with_reason" for row in self.rows):
            raise ValueError("verified byte coverage cannot omit source material")


@dataclass(frozen=True, slots=True)
class CompilationCheckpoint:
    """Rebuildable intermediate result bound to exact inputs and a stage name."""

    schema_version: int
    stage: str
    snapshot_key: SnapshotKey
    payload: dict[str, object]
    digest: ContentHash

    def __post_init__(self) -> None:
        if self.schema_version != COMPILATION_SCHEMA_VERSION:
            raise ValueError("unsupported checkpoint schema version")
        if not self.stage.strip():
            raise ValueError("checkpoints require a stage name")


@dataclass(frozen=True, slots=True)
class ReviewDecisionRecord:
    action: str
    topic_key: str
    target_note_id: NoteId | None
    target_slot: str | None
    reason: str
    origin: str
    status: str
    source_ordinals: tuple[int, ...] = ()
    evidence_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.action not in ACTIONS:
            raise ValueError("unknown review decision action")
        if self.origin not in ORIGINS:
            raise ValueError("unknown review decision origin")
        if not self.topic_key.strip() or not self.reason.strip():
            raise ValueError("review decisions require a topic and reason")


@dataclass(frozen=True, slots=True)
class ReviewOutput:
    note_id: NoteId
    path: VaultRelativePath
    role: NoteRole
    content_hash: ContentHash
    size: int
    created: bool

    def __post_init__(self) -> None:
        if self.role not in NOTE_ROLES:
            raise ValueError("unknown review output role")
        if self.size < 0:
            raise ValueError("review output size must be nonnegative")


@dataclass(frozen=True, slots=True)
class ReviewManifest:
    """Immutable producer evidence bound into one canonical manifest digest.

    It records the exact selector, recipe/version, distinct retrieval generation,
    inventory/policy bindings, ordered assets, outputs, decisions, link migrations and
    report hash. It never authorizes application by itself.
    """

    schema_version: int
    compiler_version: str
    parser_version: str
    importer_version: str
    input_kind: str
    input_note_id: NoteId | None
    input_identity_mode: str | None
    input_source_id: SourceId | None
    subject_ref: str
    subject_path: VaultRelativePath | None
    subject_hash: ContentHash
    snapshot_hash: ContentHash
    vault_revision: Revision
    retrieval_generation: str
    inventory_digest: ContentHash
    policy_digest: ContentHash
    git_head: str
    checkout_binding: CheckoutBinding
    assets: tuple[AssetExpectation, ...]
    outputs: tuple[ReviewOutput, ...]
    decisions: tuple[ReviewDecisionRecord, ...]
    link_migrations: tuple[LinkMigration, ...]
    report_hash: ContentHash
    inference_level: str
    inference_requests: int
    inference_model_family: str
    manifest_hash: ContentHash

    def __post_init__(self) -> None:
        if self.schema_version != DRAFT_SCHEMA_VERSION:
            raise ValueError("unsupported review manifest schema version")
        if self.input_kind not in {"existing", "source"}:
            raise ValueError("unknown review input kind")
        if self.input_kind == "existing":
            if self.input_note_id is None or self.input_identity_mode not in {"continue", "archive"}:
                raise ValueError("existing input requires a note id and identity mode")
            if self.input_source_id is not None:
                raise ValueError("existing input cannot carry a source id")
        else:
            if self.input_source_id is None or self.input_note_id is not None:
                raise ValueError("source input requires exactly one source id")
            if self.input_identity_mode is not None:
                raise ValueError("source input cannot carry an identity mode")
        if not self.subject_ref.strip() or not self.retrieval_generation.strip():
            raise ValueError("review manifest requires a subject and retrieval generation")
        if len(self.outputs) > MAX_CHANGED_NOTES or len(self.assets) > MAX_ASSETS:
            raise ValueError("review manifest exceeds its bounds")
        if self.inference_level not in {"none", "suggestions", "unavailable"}:
            raise ValueError("unknown inference level")
        if self.inference_requests < 0:
            raise ValueError("inference request count must be nonnegative")


@dataclass(frozen=True, slots=True)
class DraftEnvelope:
    schema_version: int
    version: ProposalVersion
    change: ChangeSet
    checkout_binding: CheckoutBinding
    retrieval_generation: str
    snapshot_hash: ContentHash
    report_hash: ContentHash
    render_manifest: tuple[tuple[str, str], ...]
    review_manifest: ReviewManifest | None = None
    previous_version_digest: ContentHash | None = None
    synthetic: bool = False

    def __post_init__(self) -> None:
        if self.schema_version not in SUPPORTED_DRAFT_SCHEMA_VERSIONS:
            raise ValueError("unsupported draft schema version")
        if not self.retrieval_generation:
            raise ValueError("draft envelopes require a retrieval generation")
        if self.render_manifest != tuple(sorted(self.render_manifest)):
            raise ValueError("render manifest entries must be sorted")
        if self.schema_version >= 2 and self.review_manifest is None:
            raise ValueError("schema 2 draft envelopes require a review manifest")
        if self.schema_version == 1 and self.review_manifest is not None:
            raise ValueError("schema 1 draft envelopes cannot carry a review manifest")


@dataclass(frozen=True, slots=True)
class PreviewSummary:
    snapshot_key: SnapshotKey
    subject_ref: str
    complete: bool
    revision: Revision
    generation: str
    topic_count: int
    grounded_count: int
    action_counts: tuple[tuple[str, int], ...]
    new_notes: int
    diagnostics: tuple[str, ...] = ()
    inference: InferencePreview | None = None

    def __post_init__(self) -> None:
        if self.topic_count < 0 or self.grounded_count < 0 or self.new_notes < 0:
            raise ValueError("preview counts must be nonnegative")
        if self.grounded_count > self.topic_count:
            raise ValueError("grounded topics cannot exceed all topics")


@dataclass(frozen=True, slots=True)
class LoadedDraft:
    envelope: DraftEnvelope
    report: CoverageReport


@dataclass(frozen=True, slots=True)
class DraftOutcome:
    status: DraftStatus
    report: CoverageReport
    version: ProposalVersion | None = None
    change: ChangeSet | None = None
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in {"draft", "blocked", "no_changes"}:
            raise ValueError("unknown draft status")
        if self.status == "draft" and (self.version is None or self.change is None):
            raise ValueError("a draft outcome requires its change set and version")
        if self.status != "draft" and (self.version is not None or self.change is not None):
            raise ValueError("blocked and no-op outcomes cannot expose an actionable change set")


def proposal_id_for(snapshot_key: SnapshotKey) -> ProposalId:
    return ProposalId(f"compiler-{snapshot_key.value.value[:32]}")


def inventory_paths_digest(paths: tuple[VaultRelativePath, ...]) -> ContentHash:
    return digest_payload(
        b"knot-base:compiler-inventory:v1\x00",
        [path.value for path in paths],
    )


def review_manifest_payload(manifest: ReviewManifest) -> dict[str, object]:
    return {
        "schema_version": manifest.schema_version,
        "compiler_version": manifest.compiler_version,
        "parser_version": manifest.parser_version,
        "importer_version": manifest.importer_version,
        "input": {
            "kind": manifest.input_kind,
            "note_id": str(manifest.input_note_id) if manifest.input_note_id is not None else None,
            "identity_mode": manifest.input_identity_mode,
            "source_id": str(manifest.input_source_id) if manifest.input_source_id is not None else None,
        },
        "subject_ref": manifest.subject_ref,
        "subject_path": manifest.subject_path.value if manifest.subject_path is not None else None,
        "subject_hash": manifest.subject_hash.value,
        "snapshot_hash": manifest.snapshot_hash.value,
        "vault_revision": manifest.vault_revision,
        "retrieval_generation": manifest.retrieval_generation,
        "inventory_digest": manifest.inventory_digest.value,
        "policy_digest": manifest.policy_digest.value,
        "git_head": manifest.git_head,
        "checkout": {
            "fingerprint": manifest.checkout_binding.fingerprint.value,
            "device": manifest.checkout_binding.device,
            "inode": manifest.checkout_binding.inode,
        },
        "assets": [
            [
                asset.path.value,
                asset.content_hash.value if asset.content_hash is not None else None,
                asset.size,
                asset.verified,
                asset.opaque,
                asset.source_ref,
                asset.diagnostic,
            ]
            for asset in manifest.assets
        ],
        "outputs": [
            [
                str(output.note_id),
                output.path.value,
                output.role,
                output.content_hash.value,
                output.size,
                output.created,
            ]
            for output in manifest.outputs
        ],
        "decisions": [
            [
                decision.action,
                decision.topic_key,
                str(decision.target_note_id) if decision.target_note_id is not None else None,
                decision.target_slot,
                decision.reason,
                decision.origin,
                decision.status,
                list(decision.source_ordinals),
                list(decision.evidence_ids),
            ]
            for decision in manifest.decisions
        ],
        "link_migrations": [
            [
                str(migration.old_note_id),
                migration.old_path.value,
                migration.old_anchor,
                str(migration.new_note_id) if migration.new_note_id is not None else None,
                migration.new_path.value,
                migration.new_anchor,
                migration.inbound_site,
                migration.status,
            ]
            for migration in manifest.link_migrations
        ],
        "report_hash": manifest.report_hash.value,
        "inference": {
            "level": manifest.inference_level,
            "requests": manifest.inference_requests,
            "model_family": manifest.inference_model_family,
        },
    }


def review_manifest_hash(manifest: ReviewManifest) -> ContentHash:
    return digest_payload(b"knot-base:compiler-review-manifest:v2\x00", review_manifest_payload(manifest))


def render_manifest_hash(entries: tuple[tuple[str, str], ...]) -> ContentHash:
    return digest_payload(b"knot-base:compiler-render-manifest:v1\x00", [list(entry) for entry in entries])


def coverage_report_hash(report: CoverageReport) -> ContentHash:
    payload = {
        "schema_version": report.schema_version,
        "snapshot_key": str(report.snapshot_key),
        "status": report.status,
        "counters": {
            "elements": report.counters.elements,
            "retained": report.counters.retained,
            "relocated": report.counters.relocated,
            "quoted": report.counters.quoted,
            "synthesized": report.counters.synthesized,
            "omitted": report.counters.omitted,
            "unresolved": report.counters.unresolved,
            "protected_bytes": report.counters.protected_bytes,
            "verified_bytes": report.counters.verified_bytes,
            "total_bytes": report.counters.total_bytes,
        },
        "rows": [
            {
                "source_ref": row.source_ref,
                "source_hash": row.source_hash.value,
                "note_id": str(row.note_id) if row.note_id is not None else None,
                "source_id": str(row.source_id) if row.source_id is not None else None,
                "node_id": str(row.node_id) if row.node_id is not None else None,
                "span": [row.span.start_byte, row.span.end_byte],
                "kind": row.kind,
                "element_hash": row.element_hash.value if row.element_hash is not None else None,
                "disposition": row.disposition,
                "destinations": [
                    {
                        "note_id": str(destination.note_id),
                        "path": destination.path.value,
                        "start_byte": destination.start_byte,
                        "end_byte": destination.end_byte,
                        "role": destination.role,
                        "element_hash": (
                            destination.element_hash.value if destination.element_hash is not None else None
                        ),
                    }
                    for destination in row.destinations
                ],
                "reason": row.reason,
            }
            for row in report.rows
        ],
        "issues": [
            {"code": issue.code, "severity": issue.severity, "subject_ref": issue.subject_ref}
            for issue in report.issues
        ],
    }
    return digest_payload(b"knot-base:compiler-coverage:v1\x00", payload)
