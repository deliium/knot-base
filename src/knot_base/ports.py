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
from knot_base.domain.identity import (
    BlobKey,
    CacheKey,
    JobId,
    NoteId,
    Revision,
    SourceId,
    VaultRelativePath,
)
from knot_base.domain.records import (
    AuditEvent,
    BlobRef,
    CanonicalRef,
    CompileRequest,
    CompileResult,
    Edge,
    EdgeCandidate,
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


class GraphRepository(Protocol):
    def neighbors(self, note_id: NoteId, at: Revision, limit: int) -> Result[tuple[Edge, ...]]: ...
    def replace_derived(self, batch: GraphBatch) -> Result[None]: ...


class RetrievalProvider(Protocol):
    def search(self, query: RetrievalQuery) -> Result[tuple[SearchHit, ...]]: ...


class EmbeddingProvider(Protocol):
    def embed(self, request: EmbeddingRequest) -> Result[tuple[Vector, ...]]: ...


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
    "DocumentParser",
    "EmbeddingProvider",
    "GraphExtractionProvider",
    "GraphRepository",
    "JobRunner",
    "KnowledgeCompiler",
    "KnowledgeRepository",
    "LLMProvider",
    "PermitVerifier",
    "ProposalStore",
    "RetrievalProvider",
    "ReviewGateway",
    "SourceStore",
    "VaultRepository",
]
