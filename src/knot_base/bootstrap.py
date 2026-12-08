"""Composition root.

Only this module binds concrete adapters. Separate frozen bundles keep read/analysis,
review and apply capabilities from bleeding into each other.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader
from knot_base.adapters.git_probe import RuntimeGitProbe
from knot_base.adapters.importers import ImporterRegistry, default_registry
from knot_base.adapters.knowledge_reader import KnowledgeReadSession
from knot_base.adapters.llm_http import HttpChatCompletions
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.note_reader import VaultNoteReader
from knot_base.adapters.retrieval_fts import FtsRetrievalIndex
from knot_base.adapters.source_store import LocalSourceReader, LocalSourceStore
from knot_base.adapters.vault_scan import FileSystemVaultInventoryProvider
from knot_base.adapters.vector_store import FileVectorStore
from knot_base.domain.compilation import InferenceProfile
from knot_base.domain.records import EmbeddingModelInfo, EmbeddingRequest, LLMReply, LLMRequest, Vector
from knot_base.domain.results import Ok, Result, err, ok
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
    VaultInventoryProvider,
    VaultRepository,
)
from knot_base.runtime.paths import XdgPaths, check_isolated, identify_vault, validate_app_dirs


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
    inventory: VaultInventoryProvider | None = None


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
    inventory: VaultInventoryProvider | None = None,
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
        inventory=inventory,
    )


def compose_inventory_provider() -> VaultInventoryProvider:
    """Bind the read-only inventory adapter. No writer capability is created."""

    return FileSystemVaultInventoryProvider()


def compose_derived_store(paths: XdgPaths, vault: Path, *, area: str = "cache") -> Result[DerivedStore]:
    """Bind the single derived writer after proving XDG/vault separation."""

    isolated = check_isolated(paths, vault)
    if not isinstance(isolated, Ok):
        return isolated
    validated = validate_app_dirs(paths)
    if not isinstance(validated, Ok):
        return validated
    if area == "cache":
        root = paths.cache
    elif area == "data":
        root = paths.data
    else:
        return err("INVALID_ARGUMENT")
    try:
        return ok(DerivedStore(root))
    except ValueError:
        return err("UNSAFE_PATH")
    except OSError:
        return err("IO_FAILURE")


def compose_note_reader(root: Path) -> VaultNoteReader:
    return VaultNoteReader(root)


def compose_knowledge_reader(root: Path) -> KnowledgeReadSession:
    """Bind a read-only pinned knowledge session. No writer capability is created."""

    return KnowledgeReadSession(root)


def compose_state_store(paths: XdgPaths, vault: Path) -> Result[DerivedStore]:
    isolated = check_isolated(paths, vault)
    if not isinstance(isolated, Ok):
        return isolated
    validated = validate_app_dirs(paths)
    if not isinstance(validated, Ok):
        return validated
    try:
        return ok(DerivedStore(paths.state))
    except ValueError:
        return err("UNSAFE_PATH")
    except OSError:
        return err("IO_FAILURE")


def compose_data_store(paths: XdgPaths) -> Result[DerivedStore]:
    validated = validate_app_dirs(paths)
    if not isinstance(validated, Ok):
        return validated
    try:
        return ok(DerivedStore(paths.data))
    except ValueError:
        return err("UNSAFE_PATH")
    except OSError:
        return err("IO_FAILURE")


def compose_retrieval_index(paths: XdgPaths, vault: Path) -> Result[FtsRetrievalIndex]:
    """Bind the rebuildable FTS5 index under XDG data, never inside the vault."""

    isolated = check_isolated(paths, vault)
    if not isinstance(isolated, Ok):
        return isolated
    validated = validate_app_dirs(paths)
    if not isinstance(validated, Ok):
        return validated
    identity = identify_vault(vault)
    if not isinstance(identity, Ok):
        return identity
    try:
        return ok(FtsRetrievalIndex(paths.data, identity.value.fingerprint))
    except ValueError:
        return err("INVALID_ARGUMENT")


def compose_vector_store(paths: XdgPaths) -> FileVectorStore:
    return FileVectorStore(paths.data)


def compose_parser() -> ObsidianMarkdownParser:
    return ObsidianMarkdownParser()


def compose_source_store(store: DerivedStore) -> LocalSourceStore:
    return LocalSourceStore(store)


def compose_compiler_reader(paths: XdgPaths, vault: Path) -> Result[DerivedStoreReader]:
    """Bind a read-only derived reader that never creates or repairs XDG state."""

    isolated = check_isolated(paths, vault)
    if not isinstance(isolated, Ok):
        return isolated
    validated = validate_app_dirs(paths)
    if not isinstance(validated, Ok):
        return validated
    return ok(DerivedStoreReader(paths.data))


def compose_compiler_cache(paths: XdgPaths, vault: Path) -> Result[tuple[DerivedStore, DerivedStoreReader]]:
    store = compose_derived_store(paths, vault, area="data")
    if not isinstance(store, Ok):
        return store
    return ok((store.value, DerivedStoreReader(paths.data)))


def compose_source_reader(reader: DerivedStoreReader) -> LocalSourceReader:
    return LocalSourceReader(reader)


def compose_llm(profile: InferenceProfile, secret: str | None) -> HttpChatCompletions:
    return HttpChatCompletions(profile, api_key=secret)


def compose_importers(parser: ObsidianMarkdownParser) -> ImporterRegistry:
    return default_registry(parser)


def compose_git_probe() -> RuntimeGitProbe:
    return RuntimeGitProbe()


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
