"""Provider-neutral Protocols. No concrete adapters live here."""

from __future__ import annotations

from typing import Protocol

from knot_base.domain.changes import (
    ApplyPermit,
    ApplyReceipt,
    ApplyRequest,
    ChangeSet,
    ProposalVersion,
    ReviewDecision,
    ReviewRequest,
)
from knot_base.domain.context import ContextBundle, ContextRequest
from knot_base.domain.identity import (
    CacheKey,
    JobId,
    NoteId,
    Revision,
    VaultRelativePath,
)
from knot_base.domain.indexes import IndexFingerprint
from knot_base.domain.records import (
    AuditEvent,
    BlobRef,
    CanonicalRef,
    CompileRequest,
    CompileResult,
    Edge,
    EdgeCandidate,
    EmbeddingModelInfo,
    EmbeddingRequest,
    GraphBatch,
    JobSpec,
    JobStatus,
    LinkQuery,
    LLMReply,
    LLMRequest,
    NoteSnapshot,
    ParsedDocument,
    RetrievalQuery,
    SearchHit,
    SourceRef,
    VaultSnapshot,
    Vector,
)
from knot_base.domain.results import Result
from knot_base.domain.retrieval import RetrievalCandidate, RetrievalRequest, RetrievalResult
from knot_base.domain.structure import DocumentTree


class VaultRepository(Protocol):
    def snapshot(self) -> Result[VaultSnapshot]: ...
    def read(self, path: VaultRelativePath, at: Revision) -> Result[NoteSnapshot]: ...


class DocumentParser(Protocol):
    def parse(self, source: SourceRef, content: bytes) -> Result[ParsedDocument]: ...


class SourceStore(Protocol):
    def read(self, ref: SourceRef, limit: int) -> Result[bytes]: ...
    def stage_local(self, content: bytes, media_type: str) -> Result[SourceRef]: ...


class KnowledgeRepository(Protocol):
    def get(self, note_id: NoteId, at: Revision) -> Result[NoteSnapshot]: ...
    def resolve(self, link: LinkQuery, at: Revision) -> Result[tuple[CanonicalRef, ...]]: ...


class GraphExtractionProvider(Protocol):
    def extract(self, document: ParsedDocument) -> Result[tuple[EdgeCandidate, ...]]: ...


class GraphIndex(Protocol):
    """Derived cross-note knowledge graph. Semantic scores never assert relations."""

    def neighbors(self, note_id: NoteId, at: Revision, limit: int) -> Result[tuple[Edge, ...]]: ...
    def replace_derived(self, batch: GraphBatch) -> Result[None]: ...


class GraphRepository(GraphIndex, Protocol):
    """Compatibility name for the existing graph-store seam."""


class StructuralIndex(Protocol):
    """Derived, rebuildable document-tree store."""

    def load(self, note_id: NoteId, at: Revision) -> Result[DocumentTree]: ...
    def store(self, tree: DocumentTree, fingerprint: IndexFingerprint) -> Result[None]: ...
    def fingerprint(self, note_id: NoteId, at: Revision) -> Result[IndexFingerprint]: ...


class LexicalIndex(Protocol):
    def search(self, query: RetrievalQuery) -> Result[tuple[RetrievalCandidate, ...]]: ...


class SemanticIndex(Protocol):
    def search(self, query: RetrievalQuery) -> Result[tuple[RetrievalCandidate, ...]]: ...
    def model_info(self) -> Result[EmbeddingModelInfo]: ...


class RetrievalProvider(Protocol):
    def search(self, query: RetrievalQuery) -> Result[tuple[SearchHit, ...]]: ...


class RetrievalStrategy(Protocol):
    """HHKR facade. L0/L1 must work without a generative model."""

    def retrieve(self, request: RetrievalRequest) -> Result[RetrievalResult]: ...


class ContextBuilder(Protocol):
    def build(self, request: ContextRequest) -> Result[ContextBundle]: ...


class EmbeddingProvider(Protocol):
    def embed(self, request: EmbeddingRequest) -> Result[tuple[Vector, ...]]: ...
    def model_info(self) -> Result[EmbeddingModelInfo]: ...


class LocalEmbeddingProvider(EmbeddingProvider, Protocol):
    """Embedding adapter that executes locally and never requires a network call."""


class LLMProvider(Protocol):
    def complete(self, request: LLMRequest) -> Result[LLMReply]: ...


class KnowledgeCompiler(Protocol):
    def compile(self, request: CompileRequest) -> Result[CompileResult]: ...


class ProposalStore(Protocol):
    def save_draft(self, change: ChangeSet) -> Result[ProposalVersion]: ...
    def load(self, version: ProposalVersion) -> Result[ChangeSet]: ...


class ReviewGateway(Protocol):
    def review(self, request: ReviewRequest) -> Result[ReviewDecision]: ...


class PermitVerifier(Protocol):
    def verify(self, request: ApplyRequest) -> Result[ApplyPermit]: ...


class ApprovalGateway(ReviewGateway, PermitVerifier, Protocol):
    """Composite for composition roots; use cases receive only one capability."""


class ChangeApplier(Protocol):
    def apply(self, change: ChangeSet, permit: ApplyPermit) -> Result[ApplyReceipt]: ...


class CacheStore(Protocol):
    def get(self, key: CacheKey) -> Result[BlobRef | None]: ...
    def put(self, key: CacheKey, content: bytes) -> Result[BlobRef]: ...


class JobRunner(Protocol):
    def submit(self, spec: JobSpec) -> Result[JobId]: ...
    def status(self, job_id: JobId) -> Result[JobStatus]: ...


class AuditStore(Protocol):
    def append(self, event: AuditEvent) -> Result[None]: ...
    def read(self, after: int, limit: int) -> Result[tuple[AuditEvent, ...]]: ...


__all__ = [
    "ApprovalGateway",
    "AuditStore",
    "CacheStore",
    "ChangeApplier",
    "ContextBuilder",
    "DocumentParser",
    "EmbeddingProvider",
    "GraphExtractionProvider",
    "GraphIndex",
    "GraphRepository",
    "JobRunner",
    "KnowledgeCompiler",
    "KnowledgeRepository",
    "LLMProvider",
    "LexicalIndex",
    "LocalEmbeddingProvider",
    "PermitVerifier",
    "ProposalStore",
    "RetrievalProvider",
    "RetrievalStrategy",
    "ReviewGateway",
    "SemanticIndex",
    "SourceStore",
    "StructuralIndex",
    "VaultRepository",
]
