"""Composition root.

Only this module binds concrete adapters. Separate frozen bundles keep read/analysis,
review and apply capabilities from bleeding into each other.
"""

from __future__ import annotations

from dataclasses import dataclass

from knot_base.domain.records import EmbeddingModelInfo, EmbeddingRequest, LLMReply, LLMRequest, Vector
from knot_base.domain.results import Result, err
from knot_base.ports import (
    AuditStore,
    CacheStore,
    ChangeApplier,
    ContextBuilder,
    DocumentParser,
    EmbeddingProvider,
    GraphRepository,
    KnowledgeRepository,
    LexicalIndex,
    LLMProvider,
    PermitVerifier,
    ProposalStore,
    RetrievalProvider,
    RetrievalStrategy,
    ReviewGateway,
    SemanticIndex,
    SourceStore,
    StructuralIndex,
    VaultRepository,
)


@dataclass(frozen=True, slots=True)
class ReadAnalysisBundle:
    vault: VaultRepository
    parser: DocumentParser
    sources: SourceStore
    knowledge: KnowledgeRepository
    graph: GraphRepository
    retrieval: RetrievalProvider
    cache: CacheStore
    audit: AuditStore
    embeddings: EmbeddingProvider | None = None
    llm: LLMProvider | None = None
    structural: StructuralIndex | None = None
    lexical: LexicalIndex | None = None
    semantic: SemanticIndex | None = None
    retrieval_strategy: RetrievalStrategy | None = None
    context_builder: ContextBuilder | None = None


@dataclass(frozen=True, slots=True)
class ReviewBundle:
    proposals: ProposalStore
    gateway: ReviewGateway


@dataclass(frozen=True, slots=True)
class ApplyBundle:
    proposals: ProposalStore
    verifier: PermitVerifier
    applier: ChangeApplier


def compose_read_analysis(
    *,
    vault: VaultRepository,
    parser: DocumentParser,
    sources: SourceStore,
    knowledge: KnowledgeRepository,
    graph: GraphRepository,
    retrieval: RetrievalProvider,
    cache: CacheStore,
    audit: AuditStore,
    embeddings: EmbeddingProvider | None = None,
    llm: LLMProvider | None = None,
    structural: StructuralIndex | None = None,
    lexical: LexicalIndex | None = None,
    semantic: SemanticIndex | None = None,
    retrieval_strategy: RetrievalStrategy | None = None,
    context_builder: ContextBuilder | None = None,
) -> ReadAnalysisBundle:
    return ReadAnalysisBundle(
        vault=vault,
        parser=parser,
        sources=sources,
        knowledge=knowledge,
        graph=graph,
        retrieval=retrieval,
        cache=cache,
        audit=audit,
        embeddings=embeddings,
        llm=llm,
        structural=structural,
        lexical=lexical,
        semantic=semantic,
        retrieval_strategy=retrieval_strategy,
        context_builder=context_builder,
    )


def compose_review(*, proposals: ProposalStore, gateway: ReviewGateway) -> ReviewBundle:
    return ReviewBundle(proposals=proposals, gateway=gateway)


def compose_apply(*, proposals: ProposalStore, verifier: PermitVerifier, applier: ChangeApplier) -> ApplyBundle:
    return ApplyBundle(proposals=proposals, verifier=verifier, applier=applier)


class UnavailableEmbeddingProvider:
    def embed(self, request: EmbeddingRequest) -> Result[tuple[Vector, ...]]:
        return err("UNAVAILABLE")

    def model_info(self) -> Result[EmbeddingModelInfo]:
        return err("UNAVAILABLE")


class UnavailableLLMProvider:
    def complete(self, request: LLMRequest) -> Result[LLMReply]:
        return err("UNAVAILABLE")
