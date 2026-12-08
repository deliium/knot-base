"""Derived retrieval-index values: generations, search units and typed responses.

Everything here is rebuildable local state. Canonical note UUIDs, note hashes and source
byte spans are the identity; a local rowid, index generation or structural node never
becomes a note identity. Retrieval never returns a citation without a verified note or
source span, and similarity never becomes a canonical relation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

from knot_base.domain.context import ContextBundle
from knot_base.domain.identity import ContentHash, NoteId, Revision, StructuralNodeId, VaultRelativePath
from knot_base.domain.knowledge import EvidenceId
from knot_base.domain.records import EvidenceRef
from knot_base.domain.retrieval import (
    RETRIEVAL_SCHEMA_VERSION,
    EvidenceOrigin,
    RetrievalCandidate,
    RetrievalLevel,
    RetrievalResult,
    RetrievalResultType,
)
from knot_base.domain.search_tokens import MAX_QUERY_BYTES, MAX_QUERY_TERMS
from knot_base.domain.structure import SourceSpan

RETRIEVAL_INDEX_SCHEMA_VERSION = 2
INDEX_FORMAT_VERSION = "sqlite-fts5-v2"
SEGMENTATION_VERSION = "document-tree-units-v1"
MAX_INDEX_UNITS = 100_000
MAX_INDEX_BYTES = 512 * 1024 * 1024
MAX_UNIT_FIELD_BYTES = 64 * 1024
MAX_UNIT_BYTES = 256 * 1024
MAX_DENSE_VECTORS = 25_000
MAX_EXTERNAL_HINTS = 100
MAX_CONTEXT_RESERVE = 1_000_000
DEFAULT_LIMIT = 10
DEFAULT_CONTEXT_TOKENS = 1_024
DEFAULT_CONTEXT_BYTES = 16 * 1024
DEFAULT_CONTEXT_CHARACTERS = 8_192

SearchFeed = Literal["identity", "lexical", "surface", "structural", "suffix", "graph", "dense"]
DenseMode = Literal["off", "local"]
DenseVariant = Literal["raw-leaf-v1", "heading-leaf-v1"]
SEARCH_FEEDS = frozenset({"identity", "lexical", "surface", "structural", "suffix", "graph", "dense"})
DENSE_MODES = frozenset({"off", "local"})
DENSE_VARIANTS = frozenset({"raw-leaf-v1", "heading-leaf-v1"})
# BM25 column weights for title, aliases, path, metadata, heading, body, caption.
BM25_WEIGHTS = (8.0, 6.0, 4.0, 2.0, 5.0, 1.0, 3.0)
RRF_K = 60


@dataclass(frozen=True, slots=True, order=True)
class SourceLocator:
    """Exact original-source coordinates retained beside a note citation."""

    source_id: str
    snapshot_hash: ContentHash
    start_byte: int
    end_byte: int

    def __post_init__(self) -> None:
        if not isinstance(self.source_id, str) or not self.source_id.strip():
            raise ValueError("source locator requires a source id")
        if self.start_byte < 0 or self.end_byte <= self.start_byte:
            raise ValueError("source locator span must be a nonempty interval")


@dataclass(frozen=True, slots=True)
class SearchUnit:
    """One immutable indexing input derived from canonical bytes and a document tree."""

    note_id: NoteId
    note_hash: ContentHash
    node_id: StructuralNodeId
    span: SourceSpan
    heading_path: tuple[str, ...]
    block_kind: str
    fields: tuple[tuple[str, str], ...]
    result_type: RetrievalResultType = "block"
    origin: EvidenceOrigin = "canonical_note"
    evidence_id: EvidenceId | None = None
    source_locator: SourceLocator | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.note_hash, ContentHash):
            raise ValueError("search unit requires a content hash")
        if not str(self.node_id):
            raise ValueError("search unit requires a structural node id")
        if self.span.end_byte <= self.span.start_byte:
            raise ValueError("search unit requires a nonempty span")
        if any(not heading.strip() for heading in self.heading_path):
            raise ValueError("search unit heading entries must be nonempty")
        if not isinstance(self.fields, tuple) or not self.fields:
            raise ValueError("search unit requires fields")
        names = [name for name, _text in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("search unit fields must be unique")
        allowed = {"title", "aliases", "path", "metadata", "heading", "body", "caption"}
        if any(name not in allowed for name in names):
            raise ValueError("unknown search unit field")
        for name, text in self.fields:
            if not isinstance(text, str):
                raise ValueError("search unit field text must be a string")
            if len(text.encode("utf-8")) > MAX_UNIT_FIELD_BYTES:
                raise ValueError(f"search unit field {name} is too large")
        if self.result_type not in {"note", "section", "block", "evidence"}:
            raise ValueError("unknown search result type")
        if self.origin not in {"canonical_note", "source_original", "derived_index"}:
            raise ValueError("unknown search unit origin")
        if self.origin == "source_original":
            if self.evidence_id is None or self.source_locator is None:
                raise ValueError("a source-original unit requires evidence and a source locator")
            if self.result_type != "evidence":
                raise ValueError("a source-original unit must be an evidence result")
        elif self.source_locator is not None:
            raise ValueError("only source-original units carry a source locator")

    @property
    def key(self) -> UnitKey:
        return UnitKey(self.note_id, self.span.start_byte, self.span.end_byte)

    def field(self, name: str) -> str:
        return next((text for field_name, text in self.fields if field_name == name), "")


@dataclass(frozen=True, slots=True, order=True)
class UnitKey:
    """A view-scoped unit identity; never persisted as a note identity."""

    note_id: NoteId
    start_byte: int
    end_byte: int


@dataclass(frozen=True, slots=True)
class VerifiedCitation:
    """A citation sidecar whose note coordinates were re-verified against current bytes."""

    note_id: NoteId
    note_hash: ContentHash
    path: VaultRelativePath
    node_id: StructuralNodeId
    span: SourceSpan
    heading_path: tuple[str, ...]
    result_type: RetrievalResultType
    origin: EvidenceOrigin
    evidence: EvidenceRef | None = None
    source_locator: SourceLocator | None = None
    attachments: tuple[VaultRelativePath, ...] = ()

    def __post_init__(self) -> None:
        if self.origin not in {"canonical_note", "source_original", "derived_index"}:
            raise ValueError("unknown citation origin")
        if self.origin == "source_original" and self.source_locator is None:
            raise ValueError("a source-original citation requires a source locator")
        if self.attachments != tuple(sorted(self.attachments)):
            raise ValueError("citation attachments must be sorted")


@dataclass(frozen=True, slots=True)
class FeedContribution:
    feed: SearchFeed
    rank: int
    weight_numerator: int = 1
    weight_denominator: int = 1

    def __post_init__(self) -> None:
        if self.feed not in SEARCH_FEEDS:
            raise ValueError("unknown search feed")
        if self.rank < 1:
            raise ValueError("feed rank must be positive")
        if self.weight_denominator <= 0 or self.weight_numerator <= 0:
            raise ValueError("feed weight must be positive")


@dataclass(frozen=True, slots=True)
class SearchHit:
    candidate: RetrievalCandidate
    citation: VerifiedCitation
    contributions: tuple[FeedContribution, ...] = ()

    def __post_init__(self) -> None:
        if self.candidate.note_id != self.citation.note_id:
            raise ValueError("search hit candidate and citation disagree on note identity")
        if self.candidate.span != self.citation.span:
            raise ValueError("search hit candidate and citation disagree on span")


@dataclass(frozen=True, slots=True)
class IndexCoverage:
    """Explicit coverage so a partial snapshot is never presented as complete."""

    notes: int = 0
    units: int = 0
    omitted_notes: tuple[NoteId, ...] = ()
    omitted_units: int = 0
    reasons: tuple[str, ...] = ()
    complete: bool = True

    def __post_init__(self) -> None:
        if min(self.notes, self.units, self.omitted_units) < 0:
            raise ValueError("index coverage counts must be nonnegative")
        if self.omitted_notes != tuple(sorted(self.omitted_notes)):
            raise ValueError("omitted notes must be sorted")
        if self.omitted_notes and self.complete:
            raise ValueError("coverage with omitted notes cannot be complete")

    @property
    def partial(self) -> bool:
        return not self.complete


@dataclass(frozen=True, slots=True)
class ContextSelection:
    """A rendered context bundle plus per-selection provenance records."""

    bundle: ContextBundle
    rendered: str
    records: tuple[SelectionRecord, ...] = ()

    def __post_init__(self) -> None:
        if not self.records and not self.bundle.abstained:
            raise ValueError("a nonempty context selection requires provenance records")


@dataclass(frozen=True, slots=True)
class SelectionRecord:
    ordinal: int
    reason: str
    citation: VerifiedCitation

    def __post_init__(self) -> None:
        if self.ordinal < 0:
            raise ValueError("selection ordinal must be nonnegative")
        if not self.reason.strip():
            raise ValueError("selection reason is required")


@dataclass(frozen=True, slots=True)
class SearchResponse:
    schema_version: int
    revision: Revision
    generation: str
    requested_level: RetrievalLevel
    effective_level: RetrievalLevel
    result: RetrievalResult
    hits: tuple[SearchHit, ...] = ()
    exploratory: tuple[RetrievalCandidate, ...] = ()
    context: ContextSelection | None = None
    feeds: tuple[str, ...] = ()
    partial: bool = False
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.schema_version != RETRIEVAL_SCHEMA_VERSION:
            raise ValueError("unsupported retrieval schema version")
        if not self.revision:
            raise ValueError("search response requires a revision")
        if not self.generation:
            raise ValueError("search response requires an index generation")
        if len({hit.candidate.rank for hit in self.hits}) != len(self.hits):
            raise ValueError("search hit ranks must be unique")
        if self.result.abstained and self.hits:
            raise ValueError("an abstained result cannot carry hits")


@dataclass(frozen=True, slots=True)
class IndexBuildSummary:
    generation: str
    revision: Revision
    backend: str
    added: int
    updated: int
    removed: int
    unchanged: int
    units: int
    elapsed_ms: int
    rebuilt: bool = False
    coverage: IndexCoverage = field(default_factory=IndexCoverage)
    scanned: int = 0
    reason: str | None = None
    durability_uncertain: bool = False

    def __post_init__(self) -> None:
        if not self.generation or not self.revision:
            raise ValueError("build summary requires a generation and revision")
        if min(self.added, self.updated, self.removed, self.unchanged, self.units, self.elapsed_ms, self.scanned) < 0:
            raise ValueError("build summary counts must be nonnegative")
        if not isinstance(self.durability_uncertain, bool):
            raise ValueError("durability_uncertain must be a boolean")


@dataclass(frozen=True, slots=True)
class SearchOptions:
    """Validated public search options. Explicit filters are hard constraints."""

    query: str
    limit: int = DEFAULT_LIMIT
    level: RetrievalLevel = "L1_STRUCTURAL"
    note: NoteId | None = None
    path: VaultRelativePath | None = None
    source_id: str | None = None
    heading: str | None = None
    tag: str | None = None
    origin: NoteId | None = None
    graph: bool = False
    dense: DenseMode = "off"
    dense_variant: DenseVariant = "heading-leaf-v1"
    context_tokens: int | None = DEFAULT_CONTEXT_TOKENS
    context_bytes: int = DEFAULT_CONTEXT_BYTES
    context_characters: int = DEFAULT_CONTEXT_CHARACTERS
    feeds: tuple[SearchFeed, ...] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.query, str) or not self.query.strip():
            raise ValueError("search query text is required")
        if len(self.query.encode("utf-8")) > MAX_QUERY_BYTES:
            raise ValueError("search query is too large")
        try:
            term_count = len(_query_terms(self.query))
        except ValueError as exc:
            raise ValueError("search query terms are invalid") from exc
        if term_count > MAX_QUERY_TERMS and self.note is None and self.path is None:
            raise ValueError("search query has too many terms")
        if type(self.limit) is not int or not 1 <= self.limit <= 100:
            raise ValueError("search limit is out of range")
        if self.level not in {"L0_DIRECT", "L1_STRUCTURAL", "L2_REASONING", "L3_DEEP"}:
            raise ValueError("unknown retrieval level")
        if self.heading is not None and (not self.heading.strip() or len(self.heading) > 512):
            raise ValueError("heading filter is invalid")
        if self.tag is not None and (not self.tag.strip() or len(self.tag) > 128):
            raise ValueError("tag filter is invalid")
        if self.source_id is not None and (not self.source_id.strip() or len(self.source_id) > 256):
            raise ValueError("source filter is invalid")
        if self.dense not in DENSE_MODES:
            raise ValueError("unknown dense mode")
        if self.dense_variant not in DENSE_VARIANTS:
            raise ValueError("unknown dense variant")
        if self.dense_variant != "heading-leaf-v1" and self.dense != "local":
            raise ValueError("a dense variant requires local dense mode")
        if self.context_tokens is not None:
            if type(self.context_tokens) is not int or not 0 <= self.context_tokens <= MAX_CONTEXT_RESERVE:
                raise ValueError("context token budget is out of range")
            if self.context_tokens > 0 and (self.context_bytes <= 0 or self.context_characters <= 0):
                raise ValueError("context byte and character budgets must be positive")
        if self.feeds is not None:
            if not self.feeds or len(set(self.feeds)) != len(self.feeds):
                raise ValueError("benchmark feeds must be unique and nonempty")
            if any(feed not in SEARCH_FEEDS for feed in self.feeds):
                raise ValueError("unknown benchmark feed")

    @property
    def context_enabled(self) -> bool:
        return self.context_tokens is not None and self.context_tokens > 0


@dataclass(frozen=True, slots=True)
class IndexRow:
    """Storage-neutral representation of one persisted derived search unit."""

    row_id: int
    note_id: NoteId
    note_hash: ContentHash
    node_id: StructuralNodeId
    span: SourceSpan
    heading_path: tuple[str, ...]
    block_kind: str
    path: VaultRelativePath
    result_type: RetrievalResultType
    title: str
    aliases: str
    metadata: str
    heading: str
    body: str
    caption: str
    origin: EvidenceOrigin = "canonical_note"
    evidence_id: EvidenceId | None = None
    source_locator: SourceLocator | None = None

    def __post_init__(self) -> None:
        if self.row_id < 1:
            raise ValueError("index row id must be positive")
        if self.origin not in {"canonical_note", "source_original", "derived_index"}:
            raise ValueError("unknown index row origin")
        if self.origin == "source_original" and (self.evidence_id is None or self.source_locator is None):
            raise ValueError("a source-original row requires evidence and a source locator")

    @property
    def key(self) -> UnitKey:
        return UnitKey(self.note_id, self.span.start_byte, self.span.end_byte)


@dataclass(frozen=True, slots=True)
class IndexRowHit:
    row: IndexRow
    feed: SearchFeed
    rank: int


@dataclass(frozen=True, slots=True)
class DenseCandidate:
    """A similarity candidate; never an asserted fact or citation by itself."""

    note_id: NoteId
    note_hash: ContentHash
    node_id: StructuralNodeId
    span: SourceSpan
    score: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.score):
            raise ValueError("dense score must be finite")


@dataclass(frozen=True, slots=True)
class ExternalCandidateHint:
    """A candidate-only hint from an external ranker; never a citation."""

    handle: str
    rank: int
    score: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.handle, str) or not self.handle.strip():
            raise ValueError("candidate hint requires a handle")
        if type(self.rank) is not int or self.rank < 1:
            raise ValueError("candidate hint rank must be positive")
        if self.score is not None:
            if isinstance(self.score, bool) or not isinstance(self.score, (int, float)):
                raise ValueError("candidate hint score must be numeric")
            if not math.isfinite(float(self.score)):
                raise ValueError("candidate hint score must be finite")


@dataclass(frozen=True, slots=True)
class RetrievalExport:
    """A bounded, generation-bound projection for external ranking experiments."""

    generation: str
    revision: Revision
    handles: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not self.generation or not self.revision:
            raise ValueError("retrieval export requires a generation and revision")
        if len(self.handles) > MAX_INDEX_UNITS:
            raise ValueError("retrieval export is too large")
        keys = [handle for handle, _text in self.handles]
        if len(keys) != len(set(keys)):
            raise ValueError("retrieval export handles must be unique")
        for handle, text in self.handles:
            if not isinstance(handle, str) or not handle:
                raise ValueError("retrieval export handles must be nonempty")
            if not isinstance(text, str):
                raise ValueError("retrieval export text must be a string")


def _query_terms(text: str) -> tuple[str, ...]:
    from knot_base.domain.search_tokens import query_terms

    return query_terms(text)


__all__ = [
    "BM25_WEIGHTS",
    "DEFAULT_CONTEXT_BYTES",
    "DEFAULT_CONTEXT_CHARACTERS",
    "DEFAULT_CONTEXT_TOKENS",
    "DEFAULT_LIMIT",
    "DENSE_MODES",
    "DENSE_VARIANTS",
    "INDEX_FORMAT_VERSION",
    "MAX_CONTEXT_RESERVE",
    "MAX_DENSE_VECTORS",
    "MAX_EXTERNAL_HINTS",
    "MAX_INDEX_BYTES",
    "MAX_INDEX_UNITS",
    "MAX_UNIT_BYTES",
    "MAX_UNIT_FIELD_BYTES",
    "RETRIEVAL_INDEX_SCHEMA_VERSION",
    "RRF_K",
    "SEARCH_FEEDS",
    "SEGMENTATION_VERSION",
    "ContextSelection",
    "DenseCandidate",
    "DenseMode",
    "DenseVariant",
    "ExternalCandidateHint",
    "FeedContribution",
    "IndexBuildSummary",
    "IndexCoverage",
    "IndexRow",
    "IndexRowHit",
    "RetrievalExport",
    "SearchFeed",
    "SearchHit",
    "SearchOptions",
    "SearchResponse",
    "SearchUnit",
    "SelectionRecord",
    "SourceLocator",
    "UnitKey",
    "VerifiedCitation",
]
