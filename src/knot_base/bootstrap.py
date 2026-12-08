"""Composition root.

Only this module binds concrete adapters. Separate frozen bundles keep read/analysis,
review and apply capabilities from bleeding into each other.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader
from knot_base.adapters.eval_compiler import load_compiler_judgments
from knot_base.adapters.eval_corpus import check_bundle_isolation, load_corpus, load_judgments, load_queries
from knot_base.adapters.eval_store import StoredRun, new_run_id, publish_run, read_run
from knot_base.adapters.git_probe import RuntimeGitProbe
from knot_base.adapters.importers import ImporterRegistry, default_registry
from knot_base.adapters.knowledge_graph import InMemoryKnowledgeGraph
from knot_base.adapters.knowledge_reader import KnowledgeReadSession
from knot_base.adapters.llm_http import HttpChatCompletions
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.note_reader import VaultNoteReader
from knot_base.adapters.retrieval_fts import FtsRetrievalIndex
from knot_base.adapters.source_store import LocalSourceReader, LocalSourceStore
from knot_base.adapters.vault_scan import FileSystemVaultInventoryProvider
from knot_base.adapters.vector_store import FileVectorStore
from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.eval_retrieval import NativePair, NativeStudy, available_arms, validate_native_pair
from knot_base.application.evaluation import arm_result, assemble_receipt
from knot_base.application.knowledge_snapshot import load_knowledge_snapshot
from knot_base.application.retrieval_queries import RetrievalQueries
from knot_base.application.retrieval_snapshot import build_retrieval_snapshot
from knot_base.domain.compilation import InferenceProfile
from knot_base.domain.eval_receipt import ArmResultV1, compare_receipts
from knot_base.domain.evaluation import NATIVE_ARM_IDS, ArmSpec, QueryV1, RetrievalTraceV1, SpanLocator
from knot_base.domain.identity import Revision
from knot_base.domain.records import EmbeddingModelInfo, EmbeddingRequest, LLMReply, LLMRequest, Vector
from knot_base.domain.results import Err, Ok, Result, err, ok
from knot_base.domain.retrieval import RetrievalLevel, RetrievalRequest
from knot_base.domain.retrieval_index import SearchFeed, SearchOptions, SearchResponse
from knot_base.domain.vault import InventoryRules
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


_LEVEL: dict[str, RetrievalLevel] = {
    "native-lexical": "L1_STRUCTURAL",
    "native-lexical-graph": "L1_STRUCTURAL",
    "native-l0": "L0_DIRECT",
    "native-l1": "L1_STRUCTURAL",
}
_NATIVE_FEEDS: tuple[SearchFeed, ...] = ("identity", "lexical", "surface", "structural", "suffix")
_LEXICAL_FEEDS: tuple[SearchFeed, ...] = ("identity", "lexical", "surface", "suffix")
_QUERY_LIMIT = 10


def _eval_request(query: QueryV1, revision: Revision, level: RetrievalLevel) -> RetrievalRequest:
    return RetrievalRequest(query=query.text, limit=_QUERY_LIMIT, at=revision, level=level)


def _eval_trace(
    query: QueryV1, state: SearchResponse, generation: str, revision: str, elapsed_ms: int
) -> RetrievalTraceV1:
    ranked_notes: list[str] = []
    ranked_spans: list[SpanLocator] = []
    for hit in state.hits:
        ranked_notes.append(hit.citation.note_id.value)
        ranked_spans.append(
            SpanLocator(
                note_id=hit.citation.note_id.value,
                start_byte=hit.citation.span.start_byte,
                end_byte=hit.citation.span.end_byte,
            )
        )
    served: list[SpanLocator] = []
    if state.context is not None:
        for record in state.context.records:
            served.append(
                SpanLocator(
                    note_id=record.citation.note_id.value,
                    start_byte=record.citation.span.start_byte,
                    end_byte=record.citation.span.end_byte,
                )
            )
    return RetrievalTraceV1(
        query_id=query.query_id,
        ranked_notes=tuple(ranked_notes),
        ranked_spans=tuple(ranked_spans),
        served_spans=tuple(served),
        abstained=state.result.abstained,
        generation=generation,
        revision=revision,
        diagnostics=state.diagnostics,
        index_builds=1,
        context_tokens=state.context.bundle.used_tokens if state.context is not None else 0,
        elapsed_ms=elapsed_ms,
    )


def _eval_index(paths: XdgPaths, vault_root: Path) -> Result[FtsRetrievalIndex]:
    validated = validate_app_dirs(paths)
    if not isinstance(validated, Ok):
        return validated
    isolated = check_isolated(paths, vault_root)
    if not isinstance(isolated, Ok):
        return isolated
    identity = identify_vault(vault_root)
    if not isinstance(identity, Ok):
        return identity
    try:
        return ok(FtsRetrievalIndex(paths.data, identity.value.fingerprint))
    except ValueError:
        return err("INVALID_ARGUMENT")


def compose_eval_native_study(
    vault_root: Path,
    paths: XdgPaths,
    queries: tuple[QueryV1, ...],
    arm_id: str,
    *,
    rebuild: bool = True,
) -> Result[NativeStudy]:
    """Run one native evaluation arm through the production read-only seams."""

    if arm_id not in NATIVE_ARM_IDS or not queries:
        return err("INVALID_ARGUMENT")
    level = _LEVEL[arm_id]
    graph_enabled = arm_id == "native-lexical-graph"
    feeds = _LEXICAL_FEEDS if arm_id in {"native-lexical", "native-lexical-graph"} else _NATIVE_FEEDS
    session = KnowledgeReadSession(vault_root)
    opened = session.open()
    if isinstance(opened, Err):
        return opened
    try:
        rules = InventoryRules()
        scanned = session.scan(rules)
        if isinstance(scanned, Err):
            return scanned
        snapshot = load_knowledge_snapshot(
            scanned.value, session, ObsidianMarkdownParser(), session=session, rules=rules, retrieval=True
        )
        if isinstance(snapshot, Err):
            return snapshot
        view_result = build_retrieval_snapshot(snapshot.value)
        if isinstance(view_result, Err):
            return view_result
        view = view_result.value
        index_result = _eval_index(paths, vault_root)
        if isinstance(index_result, Err):
            return index_result
        index = index_result.value
        expected = snapshot.value.revision

        def revalidate() -> Result[None]:
            second = session.scan(rules)
            if isinstance(second, Err):
                return second
            fresh = load_knowledge_snapshot(
                second.value, session, ObsidianMarkdownParser(), session=session, rules=rules
            )
            if isinstance(fresh, Err):
                return fresh
            if fresh.value.revision != expected:
                return err("STALE_REVISION")
            return ok(None)

        built = index.build(
            revision=view.revision,
            generation=view.generation,
            units=view.units,
            coverage=view.coverage,
            tags_by_note={meta.note_id: meta.tags for meta in view.notes},
            rebuild=rebuild,
            revalidate=revalidate,
        )
        if isinstance(built, Err):
            return built
        graph = None
        if graph_enabled:
            graph = InMemoryKnowledgeGraph(
                Revision(snapshot.value.revision.value),
                snapshot.value.confirmed_relations(),
                claims=snapshot.value.claims,
                complete=snapshot.value.complete,
            )
        started = time.monotonic()
        runner = RetrievalQueries(view, index, graph=graph, context=BudgetedContextBuilder(view))
        traces: list[RetrievalTraceV1] = []
        latencies: list[int] = []
        for query in queries:
            options = SearchOptions(
                query=query.text,
                limit=_QUERY_LIMIT,
                level=level,
                graph=graph_enabled,
                dense="off",
                feeds=feeds,
            )
            query_started = time.monotonic()
            response = runner.search(_eval_request(query, view.revision, level), options)
            latencies.append(int((time.monotonic() - query_started) * 1000))
            if isinstance(response, Err):
                return response
            traces.append(_eval_trace(query, response.value, view.generation, view.revision, latencies[-1]))
        index_bytes = sum(path.stat().st_size for path in paths.data.rglob("*") if path.is_file())
        arm = ArmSpec(
            arm_id=arm_id,
            algorithm="native-retrieval",
            status="EVALUATED",
            graph=graph_enabled,
            level=level,
            feeds=feeds,
        )
        return ok(
            NativeStudy(
                arm=arm,
                traces=tuple(traces),
                generation=view.generation,
                revision=view.revision,
                index_builds=1,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                store_root=str(paths.data),
                query_latency_ms=tuple(latencies),
                index_bytes=index_bytes,
            )
        )
    finally:
        session.close()


def compose_eval_native_pair(
    vault_root: Path,
    lexical_paths: XdgPaths,
    graph_paths: XdgPaths,
    queries: tuple[QueryV1, ...],
) -> Result[NativePair]:
    if lexical_paths.data == graph_paths.data:
        return err("INVALID_ARGUMENT")
    lexical = compose_eval_native_study(vault_root, lexical_paths, queries, "native-lexical")
    if isinstance(lexical, Err):
        return lexical
    graph = compose_eval_native_study(vault_root, graph_paths, queries, "native-lexical-graph")
    if isinstance(graph, Err):
        return graph
    checked = validate_native_pair(lexical.value, graph.value)
    if isinstance(checked, Err):
        return checked
    return ok(NativePair(lexical=lexical.value, lexical_graph=graph.value))


def _eval_registry_digest() -> Result[str]:
    registry = Path(__file__).resolve().parent / "eval_corpora.json"
    try:
        payload = json.loads(registry.read_text(encoding="utf-8"))
        return ok(str(payload["corpora"]["kb-eval-v1"]["manifest_sha256"]))
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        return err("UNAVAILABLE")


def _eval_arm_paths(paths: XdgPaths, run_id: str, name: str) -> XdgPaths:
    root = paths.cache / "eval-arms" / run_id / name
    return XdgPaths(config=paths.config, cache=paths.cache, data=root, state=paths.state, runtime=None)


def run_evaluation(
    paths: XdgPaths,
    bundle_root: Path,
    *,
    corpus_id: str,
    subset: str = "smoke",
    suite: str = "baseline",
    run_id: str | None = None,
) -> Result[StoredRun]:
    validated = validate_app_dirs(paths)
    if isinstance(validated, Err):
        return validated
    isolated = check_bundle_isolation(paths, bundle_root)
    if isinstance(isolated, Err):
        return isolated
    expected = _eval_registry_digest()
    if isinstance(expected, Err):
        return expected
    verified = load_corpus(corpus_id, bundle_root, subset, expected_manifest_sha256=expected.value)
    if isinstance(verified, Err):
        return verified
    queries = load_queries(verified.value)
    if isinstance(queries, Err):
        return queries
    judgments = load_judgments(verified.value)
    if isinstance(judgments, Err):
        return judgments
    compiler = load_compiler_judgments(verified.value)
    if isinstance(compiler, Err):
        return compiler
    resolved_run_id = run_id or new_run_id()
    vault_root = bundle_root / "vault" / subset
    pair = compose_eval_native_pair(
        vault_root,
        _eval_arm_paths(paths, resolved_run_id, "lexical"),
        _eval_arm_paths(paths, resolved_run_id, "graph"),
        queries.value,
    )
    if isinstance(pair, Err):
        return pair
    arms = [
        arm_result(pair.value.lexical, judgments.value),
        arm_result(pair.value.lexical_graph, judgments.value),
    ]
    for arm_id in ("native-l0", "native-l1"):
        study = compose_eval_native_study(
            vault_root,
            _eval_arm_paths(paths, resolved_run_id, arm_id),
            queries.value,
            arm_id,
        )
        if isinstance(study, Err):
            return study
        arms.append(arm_result(study.value, judgments.value))
    for arm in available_arms():
        if arm.arm_id in {"A", "B", "C", "D", "E", "F"}:
            arms.append(ArmResultV1(arm.arm_id, arm.status, arm.reason))
    arms.append(
        ArmResultV1(
            "compiler-fidelity",
            "NOT TESTED",
            f"{len(compiler.value)} independent case labels loaded; the real staged observation is qualified in tests.",
        )
    )
    arms.append(
        ArmResultV1(
            "review-safety",
            "NOT TESTED",
            "Disposable review/apply gates are qualified by tests/integration/test_eval_safety.py.",
        )
    )
    receipt, receipt_bytes, report = assemble_receipt(
        run_id=resolved_run_id,
        corpus_id=verified.value.corpus_id,
        revision=verified.value.revision,
        subset=subset,
        suite=suite,
        manifest_sha256=verified.value.manifest_sha256,
        public_sha256=verified.value.public_sha256,
        judgment_sha256=verified.value.judgment_sha256,
        arms=tuple(arms),
    )
    del receipt
    return publish_run(paths.data, resolved_run_id, receipt=receipt_bytes, report=report)


def report_evaluation(paths: XdgPaths, run_id: str) -> Result[StoredRun]:
    return read_run(paths.data, run_id)


def compare_evaluations(paths: XdgPaths, base_id: str, candidate_id: str) -> Result[dict[str, object]]:
    base = read_run(paths.data, base_id)
    if isinstance(base, Err):
        return base
    candidate = read_run(paths.data, candidate_id)
    if isinstance(candidate, Err):
        return candidate
    return ok(compare_receipts(base.value.receipt, candidate.value.receipt))
