"""Provider-neutral Protocols. No concrete adapters live here."""

from __future__ import annotations

from contextlib import AbstractContextManager
from pathlib import Path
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
from knot_base.domain.git import GitState
from knot_base.domain.identity import (
    CacheKey,
    JobId,
    NoteId,
    ProposalId,
    Revision,
    SourceId,
    VaultRelativePath,
)
from knot_base.domain.indexes import IndexFingerprint
from knot_base.domain.knowledge import Endpoint
from knot_base.domain.knowledge_graph import (
    ExpandedNode,
    ExpansionPage,
    GraphQuery,
    NeighborPage,
    PathResult,
)
from knot_base.domain.markdown import MarkdownDocument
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
from knot_base.domain.retrieval_index import (
    ExternalCandidateHint,
    IndexRowHit,
    RetrievalExport,
    SearchOptions,
)
from knot_base.domain.reviewed_changes import ReviewedChangeSet
from knot_base.domain.sources import ImportedSource
from knot_base.domain.structure import DocumentTree
from knot_base.domain.transactions import RecoveryStatus
from knot_base.domain.vault import InventoryRules, VaultInventory


class VaultRepository(Protocol):
    def snapshot(self) -> Result[VaultSnapshot]: ...
    def read(self, path: VaultRelativePath, at: Revision) -> Result[NoteSnapshot]: ...


class VaultInventoryProvider(Protocol):
    def scan(self, root: Path, rules: InventoryRules) -> Result[VaultInventory]: ...


class GuardedNoteReader(Protocol):
    def read(self, path: VaultRelativePath, limit: int) -> Result[bytes]: ...


class PinnedKnowledgeReadSession(Protocol):
    """Read-only session that keeps one vault root pinned across observations."""

    def scan(self, rules: InventoryRules, *, hash_paths: frozenset[str] | None = None) -> Result[VaultInventory]: ...
    def validate_root(self) -> Result[None]: ...


class GitProbe(Protocol):
    def probe(self, root: Path) -> Result[GitState]: ...


class DocumentParser(Protocol):
    def parse(self, source: SourceRef, content: bytes) -> Result[ParsedDocument]: ...


class StructuredDocumentParser(Protocol):
    def parse_document(self, path: VaultRelativePath, raw: bytes) -> Result[MarkdownDocument]: ...


class SourceStore(Protocol):
    def read(self, ref: SourceRef, limit: int) -> Result[bytes]: ...
    def stage_local(self, content: bytes, media_type: str) -> Result[SourceRef]: ...


class SourceByteReader(Protocol):
    """Bounded content-addressed source lookup by its canonical source id."""

    def read_by_id(self, source_id: SourceId, limit: int) -> Result[tuple[SourceRef, bytes]]: ...


class SourceImporter(Protocol):
    def import_source(self, ref: SourceRef, raw: bytes) -> Result[ImportedSource]: ...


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


class TypedKnowledgeGraph(Protocol):
    """Read-only typed graph over one validated snapshot revision."""

    def neighbors(self, endpoint: Endpoint, query: GraphQuery) -> Result[NeighborPage]: ...
    def expand(self, endpoint: Endpoint, query: GraphQuery) -> Result[tuple[ExpandedNode, ...]]: ...
    def path(self, source: Endpoint, target: Endpoint, query: GraphQuery) -> Result[PathResult]: ...


class BoundedKnowledgeGraph(TypedKnowledgeGraph, Protocol):
    """Typed graph that reports truncation for bounded expansion."""

    def expand_bounded(
        self,
        endpoint: Endpoint,
        query: GraphQuery,
        *,
        visited: set[tuple[str, str]] | None = None,
        edges_examined: int = 0,
    ) -> Result[ExpansionPage]: ...


class StructuralIndex(Protocol):
    """Derived, rebuildable document-tree store."""

    def load(self, note_id: NoteId, at: Revision) -> Result[DocumentTree]: ...
    def store(self, tree: DocumentTree, fingerprint: IndexFingerprint) -> Result[None]: ...
    def fingerprint(self, note_id: NoteId, at: Revision) -> Result[IndexFingerprint]: ...


class DerivedArtifactReader(Protocol):
    """Read-only derived-artifact lookup that never creates or chmods a root."""

    def read_json(self, key: CacheKey, limit: int) -> Result[dict[str, object] | None]: ...
    def read_bytes(self, key: CacheKey, limit: int) -> Result[bytes | None]: ...


class DerivedArtifactStore(DerivedArtifactReader, Protocol):
    def write_json(self, key: CacheKey, payload: dict[str, object], *, max_bytes: int) -> Result[None]: ...
    def write_bytes(self, key: CacheKey, content: bytes) -> Result[None]: ...
    def list_keys(self, prefix: CacheKey) -> Result[tuple[CacheKey, ...]]: ...
    def delete_key(self, key: CacheKey) -> Result[None]: ...
    def prune(self, prefix: CacheKey, keep_keys: tuple[CacheKey, ...]) -> Result[tuple[CacheKey, ...]]: ...
    def lock(self, key: CacheKey) -> AbstractContextManager[None]: ...


class CompilerArtifactStore(DerivedArtifactStore, Protocol):
    """Derived store seam with a stable crash-releasing advisory lock."""

    def advisory_lock(self, key: CacheKey) -> AbstractContextManager[None]: ...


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


class RetrievalIndexReader(Protocol):
    """Read-only derived lexical/structural index view."""

    def generation(self) -> Result[str]: ...
    def search(self, generation: str, options: SearchOptions) -> Result[tuple[IndexRowHit, ...]]: ...


class QmdCandidateProvider(Protocol):
    """Candidate-only external ranker seam. Hints are never citations."""

    def rank(self, request: RetrievalRequest, export: RetrievalExport) -> Result[tuple[ExternalCandidateHint, ...]]: ...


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
    def apply_reviewed(self, change: ReviewedChangeSet, permit: ApplyPermit) -> Result[ApplyReceipt]: ...
    def recover(self, transaction_id: str, action: str) -> Result[RecoveryStatus]: ...


class ReviewStateStore(Protocol):
    def load(self, proposal_id: ProposalId) -> Result[dict[str, object] | None]: ...
    def compare_and_swap(
        self,
        proposal_id: ProposalId,
        expected_sequence: int | None,
        payload: dict[str, object],
    ) -> Result[None]: ...
    def append_audit(self, proposal_id: ProposalId, payload: dict[str, object]) -> Result[None]: ...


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
    "BoundedKnowledgeGraph",
    "CacheStore",
    "ChangeApplier",
    "CompilerArtifactStore",
    "ContextBuilder",
    "DerivedArtifactReader",
    "DerivedArtifactStore",
    "DocumentParser",
    "EmbeddingProvider",
    "GitProbe",
    "GraphExtractionProvider",
    "GraphIndex",
    "GraphRepository",
    "GuardedNoteReader",
    "JobRunner",
    "KnowledgeCompiler",
    "KnowledgeRepository",
    "LLMProvider",
    "LexicalIndex",
    "LocalEmbeddingProvider",
    "PermitVerifier",
    "ProposalStore",
    "QmdCandidateProvider",
    "RetrievalIndexReader",
    "RetrievalProvider",
    "RetrievalStrategy",
    "ReviewGateway",
    "ReviewStateStore",
    "SemanticIndex",
    "SourceByteReader",
    "SourceImporter",
    "SourceStore",
    "StructuralIndex",
    "StructuredDocumentParser",
    "VaultInventoryProvider",
    "VaultRepository",
]
