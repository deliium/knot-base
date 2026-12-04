"""Immutable domain records shared by provider ports."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from knot_base.domain.identity import (
    BlobKey,
    ChunkId,
    ContentHash,
    NoteId,
    Revision,
    SourceId,
    VaultRelativePath,
)
from knot_base.domain.results import Issue

if TYPE_CHECKING:
    from knot_base.domain.changes import ChangeSet

BLOCK_KINDS = frozenset(
    {
        "paragraph",
        "heading",
        "table",
        "code",
        "formula",
        "image",
        "diagram",
        "callout",
        "list",
        "quote",
        "citation",
        "raw",
    }
)


@dataclass(frozen=True, slots=True)
class ByteSpan:
    start: int
    end: int

    def __post_init__(self) -> None:
        if self.start < 0 or self.end <= self.start:
            raise ValueError("byte span must be a nonempty half-open interval")


@dataclass(frozen=True, slots=True)
class SectionLabel:
    label: str

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise ValueError("section label must be nonempty")


Locator = ByteSpan | SectionLabel


@dataclass(frozen=True, slots=True)
class SourceRef:
    id: SourceId
    content_hash: ContentHash
    media_type: str
    size: int

    def __post_init__(self) -> None:
        if not self.media_type:
            raise ValueError("media type is required")
        if self.size < 0:
            raise ValueError("source size must be nonnegative")


@dataclass(frozen=True, slots=True)
class BlobRef:
    key: BlobKey
    content_hash: ContentHash
    size: int

    def __post_init__(self) -> None:
        if not self.key:
            raise ValueError("blob key is required")
        if self.size < 0:
            raise ValueError("blob size must be nonnegative")


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    source_id: SourceId
    source_hash: ContentHash
    locator: Locator


@dataclass(frozen=True, slots=True)
class Block:
    kind: str
    text: str
    evidence: EvidenceRef | None = None

    def __post_init__(self) -> None:
        if self.kind not in BLOCK_KINDS:
            raise ValueError("unknown block kind")


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    source: SourceRef
    blocks: tuple[Block, ...]
    attachments: tuple[BlobRef, ...]
    issues: tuple[Issue, ...]
    parser_version: str


@dataclass(frozen=True, slots=True)
class Entry:
    path: VaultRelativePath
    raw_hash: ContentHash
    size: int
    note_id: NoteId | None = None


@dataclass(frozen=True, slots=True)
class VaultSnapshot:
    revision: Revision
    git_head: str
    entries: tuple[Entry, ...]

    def __post_init__(self) -> None:
        if not (len(self.git_head) in {40, 64} and all(char in "0123456789abcdef" for char in self.git_head)):
            raise ValueError("git head must be a lowercase hex object id")


@dataclass(frozen=True, slots=True)
class NoteSnapshot:
    entry: Entry
    raw_bytes: bytes


@dataclass(frozen=True, slots=True)
class CanonicalRef:
    note_id: NoteId
    path: VaultRelativePath
    raw_hash: ContentHash


@dataclass(frozen=True, slots=True)
class LinkQuery:
    origin: CanonicalRef
    text: str
    heading: str | None = None
    block: str | None = None


@dataclass(frozen=True, slots=True)
class EdgeCandidate:
    relation: str
    source: CanonicalRef
    target: CanonicalRef | None
    evidence: EvidenceRef


@dataclass(frozen=True, slots=True)
class Edge:
    relation: str
    source: CanonicalRef
    target: CanonicalRef | None
    evidence: EvidenceRef


@dataclass(frozen=True, slots=True)
class GraphBatch:
    revision: Revision
    edges: tuple[Edge, ...]


@dataclass(frozen=True, slots=True)
class RetrievalQuery:
    text: str
    limit: int
    at: Revision

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("query text is required")
        if self.limit <= 0 or self.limit > 10_000:
            raise ValueError("limit is out of range")


@dataclass(frozen=True, slots=True)
class SearchHit:
    ref: CanonicalRef
    rank: float
    evidence: tuple[EvidenceRef, ...]

    def __post_init__(self) -> None:
        if not math.isfinite(self.rank):
            raise ValueError("rank must be finite")


@dataclass(frozen=True, slots=True)
class EmbeddingRequest:
    texts: tuple[str, ...]
    model: str
    dimensions: int

    def __post_init__(self) -> None:
        if not self.texts or len(self.texts) > 1024:
            raise ValueError("embedding batch size is out of range")
        if not self.model:
            raise ValueError("model id is required")
        if self.dimensions <= 0 or self.dimensions > 65536:
            raise ValueError("dimensions are out of range")


@dataclass(frozen=True, slots=True)
class Vector:
    values: tuple[float, ...]

    def __post_init__(self) -> None:
        if not self.values or not all(math.isfinite(value) for value in self.values):
            raise ValueError("vector values must be finite and nonempty")


@dataclass(frozen=True, slots=True)
class LLMRequest:
    text: str
    model: str
    max_tokens: int
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.text:
            raise ValueError("prompt text is required")
        if not self.model:
            raise ValueError("model id is required")
        if self.max_tokens <= 0 or self.max_tokens > 1_000_000:
            raise ValueError("max_tokens is out of range")


@dataclass(frozen=True, slots=True)
class LLMReply:
    text: str
    model: str


@dataclass(frozen=True, slots=True)
class CompileRequest:
    source_refs: tuple[SourceRef, ...]
    base_revision: Revision
    policy_digest: ContentHash


@dataclass(frozen=True, slots=True)
class CompileResult:
    issues: tuple[Issue, ...]
    changesets: tuple[ChangeSet, ...] = ()


@dataclass(frozen=True, slots=True)
class JobSpec:
    kind: Literal["parse", "compile", "index", "recover"]
    refs: tuple[str, ...]
    idempotency_key: str

    def __post_init__(self) -> None:
        if not self.idempotency_key:
            raise ValueError("idempotency key is required")


@dataclass(frozen=True, slots=True)
class JobStatus:
    job_id: str
    state: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class AuditEvent:
    sequence: int
    kind: str
    metadata: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.sequence < 0:
            raise ValueError("audit sequence must be nonnegative")
        forbidden = {"path", "prompt", "secret", "token", "password", "diff", "content"}
        if any(key.lower() in forbidden for key, _ in self.metadata):
            raise ValueError("audit metadata contains a forbidden field")


@dataclass(frozen=True, slots=True)
class ChunkRef:
    id: ChunkId
    source_id: SourceId
    source_hash: ContentHash
    locator: Locator
