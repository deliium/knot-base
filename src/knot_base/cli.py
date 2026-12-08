"""Command-line edge for Knot Base.

Only this module prints user-facing command output. Application and domain code return
typed results; the CLI projects them to text/JSON and exit codes.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.metadata
import json
import os
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from knot_base.adapters.apply_journal import ApplyJournal
from knot_base.adapters.change_applier import VaultChangeApplier
from knot_base.adapters.derived_store import DerivedStoreReader
from knot_base.adapters.knowledge_graph import InMemoryKnowledgeGraph
from knot_base.adapters.portable_cache import GitCheckoutCacheStore
from knot_base.adapters.review_state import JsonReviewStateStore
from knot_base.adapters.terminal_review import TerminalReviewGateway
from knot_base.application.cache_workflow import populate_protected_stats, referenced_keys
from knot_base.application.compiler import CompilerService
from knot_base.application.compiler_cache import CompilerCache
from knot_base.application.compiler_draft import draft_note, load_compiler_draft
from knot_base.application.context_builder import BudgetedContextBuilder
from knot_base.application.identity_plan import build_identity_plan, publish_identity_drafts
from knot_base.application.inventory import scan_inventory
from knot_base.application.knowledge_queries import inspect_evidence, resolve_entity, review_candidates
from knot_base.application.knowledge_snapshot import KnowledgeSnapshot, RecordInput, load_knowledge_snapshot
from knot_base.application.links_report import build_links_report
from knot_base.application.maintenance import prune_structural_cache
from knot_base.application.proposal_intake import (
    ReviewBaseline,
    ReviewReaders,
    ReviewSelectors,
    load_review_origin,
)
from knot_base.application.proposal_review import (
    project_review,
    projection_from_payload,
    projection_payload,
    select_subset,
)
from knot_base.application.proposal_validation import Existence, LiveVaultSession, validate_proposal
from knot_base.application.retrieval_graph import bounded_path
from knot_base.application.retrieval_queries import RetrievalQueries
from knot_base.application.retrieval_snapshot import RetrievalSnapshot, build_retrieval_snapshot
from knot_base.application.review_workflow import (
    build_apply_request,
    load_record,
    mark_validated,
    new_record,
    persist_transition,
    record_approval,
    record_rejection,
    transition,
)
from knot_base.application.source_import import import_source as run_import
from knot_base.application.source_import import stage_source
from knot_base.application.structure import StructureScanRequest, scan_structure
from knot_base.application.sync_verify import build_verification
from knot_base.bootstrap import (
    compare_evaluations,
    compose_compiler_cache,
    compose_compiler_reader,
    compose_data_store,
    compose_derived_store,
    compose_git_probe,
    compose_importers,
    compose_inventory_provider,
    compose_knowledge_reader,
    compose_llm,
    compose_note_reader,
    compose_parser,
    compose_retrieval_index,
    compose_source_reader,
    compose_source_store,
    compose_state_store,
    report_evaluation,
    run_evaluation,
)
from knot_base.diagnostics import (
    DiagnosticSink,
    SystemClock,
    SystemIdFactory,
    configure_logging,
)
from knot_base.domain.changes import CheckoutBinding, revision_digest
from knot_base.domain.compilation import (
    CompilationInput,
    CompilationLimits,
    DraftOutcome,
    ExistingArticle,
    StagedSource,
    inventory_paths_digest,
)
from knot_base.domain.compilation_codec import report_to_payload
from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.evaluation import sha256_hex
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.identity import (
    CacheKey,
    ContentHash,
    NoteId,
    ProposalId,
    Revision,
    SourceId,
    VaultFingerprint,
    VaultRelativePath,
)
from knot_base.domain.knowledge import (
    ClaimEndpoint,
    ClaimId,
    Endpoint,
    EvidenceId,
    NoteEndpoint,
    Relation,
    TemporalContext,
)
from knot_base.domain.knowledge_codec import (
    MAX_INTERCHANGE_BYTES,
    MAX_RECORD_BYTES,
    Interchange,
    InterchangeRecord,
    InterchangeSnapshot,
    LegacyView,
    RecordRefusal,
    decode_interchange,
    decode_record,
    encode_interchange,
)
from knot_base.domain.knowledge_graph import GraphQuery
from knot_base.domain.limits import MAX_MANIFEST_JSON_BYTES, MAX_NOTE_BYTES, MAX_SOURCE_BYTES
from knot_base.domain.markdown import Frontmatter, MarkdownDocument
from knot_base.domain.provenance import HttpOrigin, NoteAnchor, SourceAnchor, VaultPathOrigin
from knot_base.domain.records import BlobRef, SourceRef
from knot_base.domain.results import Err, Error, Ok, Result, err, ok
from knot_base.domain.retrieval import RetrievalLevel, RetrievalRequest
from knot_base.domain.retrieval_index import SearchOptions
from knot_base.domain.review_projection import ReviewProjection
from knot_base.domain.reviewed_changes import (
    ReviewedChangeSet,
    decode_review_changeset,
    review_digest,
    review_payload,
    review_scope,
)
from knot_base.domain.reviews import ReviewRecord
from knot_base.domain.sources import build_source_manifest, source_id_for
from knot_base.domain.structure import DocumentTree
from knot_base.domain.tree_builder import build_document_tree
from knot_base.domain.vault import InventoryRules, VaultInventory
from knot_base.ports import StructuredDocumentParser
from knot_base.runtime.doctor import DoctorReport, Status, inspect
from knot_base.runtime.paths import XdgPaths, check_isolated, discover, identify_vault, validate_app_dirs
from knot_base.runtime.safe_read import read_selected_file
from knot_base.runtime.settings import Settings, load_settings, write_settings_vault

PROGRAM = "kb"
DISTRIBUTION = "knot-base"
INSTALL_ERROR = "ERROR [INSTALL_INVALID] distribution metadata is unavailable"

EXIT_CODES: dict[str, int] = {
    "INVALID_ARGUMENT": 2,
    "INVALID_CONFIG": 2,
    "UNSAFE_PATH": 2,
    "UNAVAILABLE": 3,
    "POLICY_DENIED": 3,
    "APPROVAL_REQUIRED": 3,
    "APPROVAL_INVALID": 3,
    "NOT_FOUND": 3,
    "STALE_REVISION": 4,
    "IDENTITY_CONFLICT": 4,
    "DESTINATION_CONFLICT": 4,
    "RECOVERY_REQUIRED": 4,
    "BUSY": 4,
    "IO_FAILURE": 1,
    "INTERNAL": 1,
    "INSTALL_INVALID": 1,
}

_MEDIA_BY_EXTENSION = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".html": "text/html",
    ".htm": "text/html",
    ".txt": "text/plain",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_MEDIA_BY_NAME = {
    "markdown": "text/markdown",
    "html": "text/html",
    "text": "text/plain",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "auto": "auto",
}


def exit_code_for(code: str | None) -> int:
    if code is None:
        return 1
    return EXIT_CODES.get(code, 1)


def distribution_version() -> str | None:
    try:
        return importlib.metadata.version(DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROGRAM,
        description="Local-first, human-guided knowledge compiler for Obsidian-native Markdown.",
    )
    parser.add_argument("--version", action="store_true", help="show the installed version and exit")
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    subparsers.add_parser("version", help="print the installed distribution version")
    doctor = subparsers.add_parser("doctor", help="run read-only local diagnostics")
    doctor.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    doctor.add_argument("--json", action="store_true", help="emit one structured JSON object")
    doctor.add_argument("--verbose", action="store_true", help="emit debug diagnostics to stderr")

    init_parser = subparsers.add_parser("init", help="select an existing Git Obsidian vault for this device")
    init_parser.add_argument("--vault", type=Path, required=True, metavar="ABSOLUTE_PATH")
    init_parser.add_argument("--dry-run", action="store_true", help="preview the selection without writing config")
    init_parser.add_argument("--json", action="store_true")
    init_parser.add_argument("--verbose", action="store_true")

    vault = subparsers.add_parser("vault", help="read-only vault operations")
    vault_sub = vault.add_subparsers(dest="vault_command", metavar="SUBCOMMAND")

    inspect_parser = vault_sub.add_parser("inspect", help="inventory the vault without modifying it")
    inspect_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    inspect_parser.add_argument("--json", action="store_true")
    inspect_parser.add_argument("--verbose", action="store_true")
    inspect_parser.add_argument("--include-obsidian", action="store_true")
    inspect_parser.add_argument("--links", action="store_true", help="include link and asset counts")

    scan_parser = vault_sub.add_parser("scan", help="alias for vault inspect")
    scan_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    scan_parser.add_argument("--json", action="store_true")
    scan_parser.add_argument("--verbose", action="store_true")
    scan_parser.add_argument("--include-obsidian", action="store_true")
    scan_parser.add_argument("--links", action="store_true", help="include link and asset counts")

    parse_parser = vault_sub.add_parser("parse", help="parse one note into the loss-aware IR")
    parse_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    parse_parser.add_argument("--path", required=True, metavar="RELATIVE_PATH")
    parse_parser.add_argument("--json", action="store_true")
    parse_parser.add_argument("--verbose", action="store_true")
    parse_parser.add_argument("--require-tree", action="store_true")

    structure_parser = vault_sub.add_parser("structure", help="scan and persist structural manifests")
    structure_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    structure_parser.add_argument("--json", action="store_true")
    structure_parser.add_argument("--verbose", action="store_true")
    structure_parser.add_argument("--rebuild", action="store_true")
    structure_parser.add_argument("--prune", action="store_true")

    ids_parser = vault_sub.add_parser("ids", help="report note identity and optional UUID drafts")
    ids_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    ids_parser.add_argument("--json", action="store_true")
    ids_parser.add_argument("--verbose", action="store_true")
    ids_parser.add_argument("--write-drafts", action="store_true")

    migrate_parser = vault_sub.add_parser(
        "migrate-ids", help="report UUID identity findings without writing drafts or notes"
    )
    migrate_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    migrate_parser.add_argument("--json", action="store_true")
    migrate_parser.add_argument("--verbose", action="store_true")
    migrate_parser.add_argument("--dry-run", action="store_true", help="required read-only preview mode")

    knowledge = subparsers.add_parser("knowledge", help="read-only typed knowledge graph and provenance")
    knowledge_sub = knowledge.add_subparsers(dest="knowledge_command", metavar="SUBCOMMAND")
    path_parser = knowledge_sub.add_parser("path", help="explain a bounded confirmed path")
    path_parser.add_argument("from_endpoint", metavar="FROM")
    path_parser.add_argument("to_endpoint", metavar="TO")
    neighbors_parser = knowledge_sub.add_parser("neighbors", help="list bounded confirmed neighbours")
    neighbors_parser.add_argument("endpoint", metavar="ENDPOINT")
    resolve_parser = knowledge_sub.add_parser("resolve", help="resolve a UUID, wikilink, title or alias")
    resolve_parser.add_argument("query", metavar="QUERY")
    resolve_parser.add_argument("--origin", default=None, metavar="NOTE_UUID")
    candidates_parser = knowledge_sub.add_parser("candidates", help="inspect inert relation candidates")
    candidates_parser.add_argument("endpoint", metavar="ENDPOINT")
    candidates_parser.add_argument("--limit", type=int, default=20)
    candidates_parser.add_argument("--proposal-stdin", action="store_true")
    provenance_parser = knowledge_sub.add_parser("provenance", help="inspect one evidence anchor")
    provenance_parser.add_argument("evidence_id", metavar="EVIDENCE_UUID")
    provenance_parser.add_argument("--excerpt", action="store_true")
    lint_parser = knowledge_sub.add_parser("lint", help="validate knowledge records and produce repairs")
    export_parser = knowledge_sub.add_parser("export", help="emit the portable knowledge envelope")
    check_import_parser = knowledge_sub.add_parser(
        "check-import", help="validate a portable envelope against the vault"
    )
    for child in (
        path_parser,
        neighbors_parser,
        resolve_parser,
        candidates_parser,
        provenance_parser,
        lint_parser,
        export_parser,
        check_import_parser,
    ):
        child.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
        child.add_argument("--json", action="store_true")
        child.add_argument("--verbose", action="store_true")
    for graph_child in (path_parser, neighbors_parser):
        graph_child.add_argument("--type", action="append", dest="types", default=[], metavar="RELATION_KIND")
        graph_child.add_argument("--direction", choices=["out", "in", "both"], default="out")
        graph_child.add_argument("--as-of", default=None, metavar="UTC")
        graph_child.add_argument("--observed-by", default=None, metavar="UTC")
        graph_child.add_argument("--software", default=None)
        graph_child.add_argument("--software-version", default=None)
        graph_child.add_argument("--max-depth", type=int, default=3)
        graph_child.add_argument("--max-nodes", type=int, default=250)
        graph_child.add_argument("--max-edges", type=int, default=1000)

    lint_alias = subparsers.add_parser("lint", help="alias for knowledge lint")
    lint_alias.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    lint_alias.add_argument("--json", action="store_true")
    lint_alias.add_argument("--verbose", action="store_true")

    review_alias = subparsers.add_parser("review", help="read-only alias for proposals show")
    review_alias.add_argument("--proposal", required=True, metavar="PROPOSAL_ID")
    review_alias.add_argument("--version", type=int, required=True, metavar="N")
    review_alias.add_argument("--operation", default=None, metavar="OP_ID")
    review_alias.add_argument("--section", choices=["structure", "coverage", "assets", "links", "audit"], default=None)
    review_alias.add_argument("--json", action="store_true")
    review_alias.add_argument("--verbose", action="store_true")
    review_alias.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")

    index_parser = subparsers.add_parser("index", help="build the rebuildable local retrieval index")
    index_sub = index_parser.add_subparsers(dest="index_command", metavar="SUBCOMMAND")
    build_parser = index_sub.add_parser("build", help="build or refresh the local lexical index")
    build_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    build_parser.add_argument("--rebuild", action="store_true")
    build_parser.add_argument("--dense", choices=["off", "local"], default="off")
    build_parser.add_argument(
        "--dense-variant",
        choices=["raw-leaf-v1", "heading-leaf-v1"],
        default="heading-leaf-v1",
    )
    build_parser.add_argument("--json", action="store_true")
    build_parser.add_argument("--verbose", action="store_true")

    refresh_parser = index_sub.add_parser("refresh", help="refresh affected postings against the current verified view")
    refresh_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    refresh_parser.add_argument("--dense", choices=["off", "local"], default="off")
    refresh_parser.add_argument(
        "--dense-variant",
        choices=["raw-leaf-v1", "heading-leaf-v1"],
        default="heading-leaf-v1",
    )
    refresh_parser.add_argument("--json", action="store_true")
    refresh_parser.add_argument("--verbose", action="store_true")

    search_parser = subparsers.add_parser("search", help="offline grounded lexical/structural search")
    search_parser.add_argument("query", metavar="QUERY")
    search_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    search_parser.add_argument("--level", choices=["l0", "l1", "l2", "l3"], default="l1")
    search_parser.add_argument("--limit", type=int, default=10)
    search_parser.add_argument("--note", default=None, metavar="NOTE_UUID")
    search_parser.add_argument("--path", default=None, metavar="RELATIVE_PATH")
    search_parser.add_argument("--source", default=None, metavar="SOURCE_ID")
    search_parser.add_argument("--heading", default=None, metavar="TEXT")
    search_parser.add_argument("--tag", default=None, metavar="TAG")
    search_parser.add_argument("--origin", default=None, metavar="NOTE_UUID")
    search_parser.add_argument("--graph", action="store_true")
    search_parser.add_argument("--dense", choices=["off", "local"], default="off")
    search_parser.add_argument(
        "--dense-variant",
        choices=["raw-leaf-v1", "heading-leaf-v1"],
        default="heading-leaf-v1",
    )
    search_parser.add_argument("--context-tokens", type=int, default=1024)
    search_parser.add_argument("--json", action="store_true")
    search_parser.add_argument("--verbose", action="store_true")

    graph = subparsers.add_parser("graph", help="bounded typed graph navigation")
    graph_sub = graph.add_subparsers(dest="graph_command", metavar="SUBCOMMAND")
    graph_path = graph_sub.add_parser("path", help="explain a bounded confirmed path")
    graph_path.add_argument("--from", dest="from_endpoint", required=True, metavar="ENDPOINT")
    graph_path.add_argument("--to", dest="to_endpoint", required=True, metavar="ENDPOINT")
    graph_path.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    graph_path.add_argument("--max-hops", type=int, default=4)
    graph_path.add_argument("--kind", action="append", dest="kinds", default=[], metavar="RELATION_KIND")
    graph_path.add_argument("--direction", choices=["out", "in", "both"], default="out")
    graph_path.add_argument("--as-of", default=None, metavar="UTC_INSTANT")
    graph_path.add_argument("--json", action="store_true")
    graph_path.add_argument("--verbose", action="store_true")

    source = subparsers.add_parser("source", help="manage explicit local sources")
    source_sub = source.add_subparsers(dest="source_command", metavar="SUBCOMMAND")
    import_parser = source_sub.add_parser("import", help="validate and optionally stage a local source")
    import_parser.add_argument("--file", type=Path, required=True, metavar="ABSOLUTE_PATH")
    import_parser.add_argument(
        "--media-type",
        choices=["auto", "markdown", "html", "text", "pdf", "docx"],
        default="auto",
    )
    import_parser.add_argument("--original-name", default=None, metavar="NAME")
    import_parser.add_argument("--dry-run", action="store_true")
    import_parser.add_argument("--json", action="store_true")
    import_parser.add_argument("--verbose", action="store_true")

    ingest_parser = source_sub.add_parser("ingest", help="alias for source import")
    ingest_parser.add_argument("--file", type=Path, required=True, metavar="ABSOLUTE_PATH")
    ingest_parser.add_argument(
        "--media-type",
        choices=["auto", "markdown", "html", "text", "pdf", "docx"],
        default="auto",
    )
    ingest_parser.add_argument("--original-name", default=None, metavar="NAME")
    ingest_parser.add_argument("--dry-run", action="store_true")
    ingest_parser.add_argument("--json", action="store_true")
    ingest_parser.add_argument("--verbose", action="store_true")

    compile_parser = subparsers.add_parser("compile", help="preview, stage or inspect knowledge-compiler drafts")
    compile_sub = compile_parser.add_subparsers(dest="compile_command", metavar="SUBCOMMAND")
    preview_parser = compile_sub.add_parser("preview", help="inspect a subject and estimate a draft without writing")
    stage_parser = compile_sub.add_parser("stage", help="stage an immutable local proposal")
    for child in (preview_parser, stage_parser):
        child.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
        child.add_argument("--note", default=None, metavar="NOTE_UUID")
        child.add_argument("--source", default=None, metavar="SOURCE_ID")
        child.add_argument("--identity", choices=["continue", "archive"], default="continue")
        child.add_argument("--graph", action="store_true")
        child.add_argument("--provider", choices=["offline", "openai-local", "deepseek"], default="offline")
        child.add_argument("--synthetic", action="store_true")
        child.add_argument("--json", action="store_true")
        child.add_argument("--verbose", action="store_true")
    for child in (preview_parser, stage_parser):
        child.add_argument(
            "--offline",
            action="store_true",
            help="force the offline provider and refuse any remote request",
        )
        child.add_argument(
            "--no-llm",
            action="store_true",
            help="disable model suggestions; deterministic compilation still runs",
        )
        child.add_argument(
            "--max-cost",
            type=int,
            default=None,
            metavar="MICROS",
            help="explicit external-spend ceiling; only 0 is currently enforceable",
        )
    stage_parser.add_argument("--consent", action="append", default=[], metavar="SHA256")
    stage_parser.add_argument(
        "--resume",
        action="store_true",
        help="deprecated no-op; valid immutable drafts are always reused automatically",
    )
    show_parser = compile_sub.add_parser("show", help="inspect one immutable staged draft")
    show_parser.add_argument("--proposal", required=True, metavar="PROPOSAL_ID")
    show_parser.add_argument("--version", type=int, required=True, metavar="N")
    show_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    show_parser.add_argument("--report", action="store_true")
    show_parser.add_argument("--note", default=None, metavar="NOTE_UUID")
    show_parser.add_argument("--json", action="store_true")
    show_parser.add_argument("--verbose", action="store_true")

    proposals_parser = subparsers.add_parser("proposals", help="review, approve, reject or apply staged proposals")
    proposals_sub = proposals_parser.add_subparsers(dest="proposals_command", metavar="SUBCOMMAND")
    stage_review = proposals_sub.add_parser("stage", help="stage a local review revision")
    stage_review.add_argument("--origin", choices=["compiler", "identity", "operator"], required=True)
    stage_review.add_argument("--proposal", default=None, metavar="PROPOSAL_ID")
    stage_review.add_argument("--version", type=int, default=None, metavar="N")
    stage_review.add_argument("--draft-set", default=None, metavar="SHA256")
    stage_review.add_argument("--manifest", type=Path, default=None, metavar="ABSOLUTE_PATH")
    list_reviews = proposals_sub.add_parser("list", help="list local review revisions")
    list_reviews.add_argument("--cursor", default=None)
    list_reviews.add_argument("--limit", type=int, default=50)
    show_review = proposals_sub.add_parser("show", help="show exact review details")
    diff_review = proposals_sub.add_parser("diff", help="show the Markdown unified diff")
    for child in (show_review, diff_review):
        child.add_argument("--proposal", required=True, metavar="PROPOSAL_ID")
        child.add_argument("--version", type=int, required=True, metavar="N")
        child.add_argument("--operation", default=None, metavar="OP_ID")
        child.add_argument("--cursor", default=None)
        child.add_argument("--json", action="store_true")
        child.add_argument("--verbose", action="store_true")
        child.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    show_review.add_argument("--section", choices=["structure", "coverage", "assets", "links", "audit"], default=None)
    approve_review = proposals_sub.add_parser("approve", help="record prior human approval intent")
    reject_review = proposals_sub.add_parser("reject", help="reject a review or an explicit subset")
    apply_review = proposals_sub.add_parser("apply", help="apply an approved review revision")
    for child in (approve_review, reject_review, apply_review):
        child.add_argument("--proposal", required=True, metavar="PROPOSAL_ID")
        child.add_argument("--version", type=int, required=True, metavar="N")
        child.add_argument("--digest", required=True, metavar="SHA256")
        child.add_argument("--json", action="store_true")
        child.add_argument("--verbose", action="store_true")
        child.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    reject_review.add_argument("--exclude", action="append", default=[], metavar="OP_ID")
    reject_review.add_argument("--reason", default=None)
    for child in (stage_review, list_reviews):
        child.add_argument("--json", action="store_true")
        child.add_argument("--verbose", action="store_true")
        child.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    apply_alias = subparsers.add_parser("apply", help="alias for proposals apply")
    apply_alias.add_argument("--proposal", required=True, metavar="PROPOSAL_ID")
    apply_alias.add_argument("--version", type=int, required=True, metavar="N")
    apply_alias.add_argument("--digest", required=True, metavar="SHA256")
    apply_alias.add_argument("--json", action="store_true")
    apply_alias.add_argument("--verbose", action="store_true")
    apply_alias.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    recover_parser = subparsers.add_parser("recover", help="inspect, roll back or finalize a transaction")
    recover_parser.add_argument("--transaction", required=True, metavar="TRANSACTION_ID")
    recover_mode = recover_parser.add_mutually_exclusive_group(required=True)
    recover_mode.add_argument("--status", action="store_true")
    recover_mode.add_argument("--rollback", action="store_true")
    recover_mode.add_argument("--finalize", action="store_true")
    recover_parser.add_argument("--json", action="store_true")
    recover_parser.add_argument("--verbose", action="store_true")
    recover_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    sync_parser = subparsers.add_parser("sync", help="read-only local Git convergence observation")
    sync_sub = sync_parser.add_subparsers(dest="sync_command", metavar="SUBCOMMAND")
    sync_verify = sync_sub.add_parser("verify", help="compare local main with the last observed origin/main")
    sync_verify.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    sync_verify.add_argument("--json", action="store_true")
    sync_verify.add_argument("--verbose", action="store_true")

    cache_parser = subparsers.add_parser("cache", help="inspect or populate the optional portable cache")
    cache_sub = cache_parser.add_subparsers(dest="cache_command", metavar="SUBCOMMAND")
    cache_status = cache_sub.add_parser("status", help="report cache configuration and object counts")
    cache_populate = cache_sub.add_parser("populate", help="publish one protected-block artifact")
    cache_gc = cache_sub.add_parser("gc", help="report unreferenced immutable objects without deleting")
    for child in (cache_status, cache_populate, cache_gc):
        child.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
        child.add_argument("--json", action="store_true")
        child.add_argument("--verbose", action="store_true")
    cache_populate.add_argument("--note", required=True, metavar="NOTE_UUID")
    cache_gc.add_argument("--dry-run", action="store_true")

    eval_parser = subparsers.add_parser("eval", help="run, report or compare offline evaluations")
    eval_sub = eval_parser.add_subparsers(dest="eval_command")
    eval_run = eval_sub.add_parser("run", help="run an admitted offline evaluation suite")
    eval_run.add_argument("--corpus", default="kb-eval-v1", metavar="CORPUS_ID")
    eval_run.add_argument("--bundle", type=Path, required=True, metavar="ABSOLUTE_PATH")
    eval_run.add_argument("--subset", choices=["smoke", "medium"], default="smoke")
    eval_run.add_argument("--suite", choices=["baseline", "hhkr", "compiler"], default="baseline")
    eval_run.add_argument("--profile", default="native-baseline", metavar="PROFILE_ID")
    eval_run.add_argument("--json", action="store_true")
    eval_run.add_argument("--verbose", action="store_true")
    eval_report = eval_sub.add_parser("report", help="render one complete evaluation run")
    eval_report.add_argument("run_id")
    eval_report.add_argument("--format", choices=["json", "markdown"], default="markdown")
    eval_report.add_argument("--verbose", action="store_true")
    eval_compare = eval_sub.add_parser("compare", help="compare two compatible runs")
    eval_compare.add_argument("base_run_id")
    eval_compare.add_argument("candidate_run_id")
    eval_compare.add_argument("--format", choices=["json", "markdown"], default="markdown")
    eval_compare.add_argument("--verbose", action="store_true")
    return parser


def _print_version() -> int:
    version = distribution_version()
    if version is None:
        print(INSTALL_ERROR, file=sys.stderr)
        return 1
    print(version)
    return 0


_DOCTOR_NEXT_ACTION = {
    "INDEX_MISSING": "run `kb index build --vault <path>`",
    "INDEX_STALE": "run `kb index refresh --vault <path>`",
    "RECOVERY_REQUIRED": "inspect pending recovery with `kb recover --transaction <id> --status`",
    "BUSY": "retry after the current index operation completes",
    "UNAVAILABLE": "install a Python build with SQLite FTS5 or use a qualified interpreter",
    "UNSAFE_PATH": "move the vault or XDG directories out of overlapping/symlinked roots",
}


def _doctor_payload(report: DoctorReport, correlation_id: str) -> dict[str, object]:
    error: dict[str, object] | None
    if isinstance(report.outcome, Ok):
        error = None
    else:
        error = Error(
            report.outcome.error.code,
            retryable=report.outcome.error.retryable,
            correlation_id=correlation_id,
        ).to_public()
    return {
        "schema_version": 1,
        "ok": report.ok,
        "checks": [
            {
                "id": check.id,
                "status": check.status,
                "code": check.code,
                "next_action": _DOCTOR_NEXT_ACTION.get(check.code or ""),
            }
            for check in report.checks
        ],
        "error": error,
    }


def _print_doctor_text(report: DoctorReport) -> None:
    for check in report.checks:
        suffix = f" ({check.code})" if check.code else ""
        print(f"{check.id}: {check.status}{suffix}")
    print("OK" if report.ok else f"FAILED ({report.error_code})")


def _doctor_index_probe(root: Path, paths: XdgPaths, settings: Settings) -> tuple[Status, str | None]:
    """Read-only index health relative to the current verified projection."""

    index_result = compose_retrieval_index(paths, root)
    if isinstance(index_result, Err):
        return "failed", index_result.error.code
    index = index_result.value
    if not index.exists():
        return "skipped", "INDEX_MISSING"
    generation = index.generation()
    if isinstance(generation, Err):
        return "failed", generation.error.code
    session = compose_knowledge_reader(root)
    opened = session.open()
    if isinstance(opened, Err):
        return "failed", opened.error.code
    try:
        rules = _knowledge_rules(settings)
        scanned = session.scan(rules)
        if isinstance(scanned, Err):
            return "failed", scanned.error.code
        snapshot = load_knowledge_snapshot(
            scanned.value, session, compose_parser(), session=session, rules=rules, retrieval=True
        )
        if isinstance(snapshot, Err):
            return "failed", snapshot.error.code
        view_result = build_retrieval_snapshot(snapshot.value)
        if isinstance(view_result, Err):
            return "failed", view_result.error.code
        if generation.value != view_result.value.generation:
            return "skipped", "INDEX_STALE"
        return "ok", None
    finally:
        session.close()


def _run_doctor(args: argparse.Namespace) -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if verbose:
        sink.emit("command_started", "debug", operation="doctor")
    report = inspect(
        os.environ,
        Path.home(),
        args.vault,
        sys.platform,
        index_probe=_doctor_index_probe,
    )
    if verbose:
        for check in report.checks:
            sink.emit(
                "check_completed",
                "debug",
                operation="doctor",
                error_code=check.code if check.status == "failed" else None,
                count=1,
            )
    if report.ok:
        if verbose:
            sink.emit("command_finished", "debug", operation="doctor")
    else:
        sink.emit("command_failed", "warning", operation="doctor", error_code=report.error_code)
    if args.json:
        _print_json(_doctor_payload(report, str(request_id)))
    else:
        _print_doctor_text(report)
    return 0 if report.ok else exit_code_for(report.error_code)


def _run_init(args: argparse.Namespace) -> int:
    command = "init"
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if verbose:
        sink.emit("command_started", "debug", operation=command)
    requested = args.vault
    if requested is None or not requested.is_absolute():
        return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    paths = discover(os.environ, Path.home())
    if isinstance(paths, Err):
        return _finish_error(command, args, paths.error, str(request_id), sink)
    identity = identify_vault(requested)
    if isinstance(identity, Err):
        return _finish_error(command, args, identity.error, str(request_id), sink)
    root = identity.value.root
    isolated = check_isolated(paths.value, root)
    if isinstance(isolated, Err):
        return _finish_error(command, args, isolated.error, str(request_id), sink)
    app_dirs = validate_app_dirs(paths.value)
    if isinstance(app_dirs, Err):
        return _finish_error(command, args, app_dirs.error, str(request_id), sink)
    from knot_base.runtime.git_state import git_toplevel

    top = git_toplevel(root)
    if isinstance(top, Err):
        return _finish_error(command, args, top.error, str(request_id), sink)
    if top.value is None:
        return _finish_error(command, args, Error("UNAVAILABLE"), str(request_id), sink)
    if os.path.normpath(str(top.value)) != os.path.normpath(str(root)):
        return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    existing = load_settings(paths.value, None)
    if isinstance(existing, Err):
        return _finish_error(command, args, existing.error, str(request_id), sink)
    selected = existing.value.vault_root
    if selected is not None:
        if os.path.normpath(str(selected)) == os.path.normpath(str(root)):
            status = "unchanged"
        else:
            sink.emit("configuration_conflict", "warning", operation=command, error_code="INVALID_CONFIG")
            return _finish_error(command, args, Error("INVALID_CONFIG"), str(request_id), sink)
    elif args.dry_run:
        status = "would_select"
    else:
        written = write_settings_vault(paths.value, root)
        if isinstance(written, Err):
            return _finish_error(command, args, written.error, str(request_id), sink)
        status = "selected"
    if verbose:
        sink.emit("command_finished", "debug", operation=command)
    payload = {
        "schema_version": 1,
        "ok": True,
        "command": command,
        "result": {
            "status": status,
            "vault_selected": True,
            "dry_run": bool(args.dry_run),
            "git_available": True,
        },
        "error": None,
    }
    if args.json:
        _print_json(payload)
    else:
        print(f"status: {status}")
        print("vault: git repository root")
        print("OK")
    return 0


def _print_json(payload: dict[str, object]) -> None:
    print(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def _resolve_root(args: argparse.Namespace) -> Result[tuple[Path, XdgPaths, Settings]]:
    paths = discover(os.environ, Path.home())
    if isinstance(paths, Err):
        return paths
    settings = load_settings(paths.value, args.vault)
    if isinstance(settings, Err):
        return settings
    root = settings.value.vault_root
    if root is None:
        return Err(Error("INVALID_ARGUMENT"))
    return Ok((root, paths.value, settings.value))


def _public_diagnostics(diagnostics: tuple[Diagnostic, ...]) -> list[dict[str, object]]:
    return [
        {
            "code": diagnostic.code,
            "severity": diagnostic.severity,
            "path": diagnostic.path.value if diagnostic.path is not None else None,
            "start_byte": diagnostic.span.start_byte if diagnostic.span is not None else None,
            "end_byte": diagnostic.span.end_byte if diagnostic.span is not None else None,
        }
        for diagnostic in diagnostics
    ]


def _error_payload(command: str, error: Error, correlation_id: str) -> dict[str, object]:
    return {
        "schema_version": 1,
        "ok": False,
        "command": command,
        "stats": {},
        "diagnostics": [],
        "git": {"available": False, "head": None, "dirty": None},
        "error": Error(error.code, retryable=error.retryable, correlation_id=correlation_id).to_public(),
    }


def _finish_error(
    command: str, args: argparse.Namespace, error: Error, correlation_id: str, sink: DiagnosticSink
) -> int:
    if getattr(args, "verbose", False):
        sink.emit("command_failed", "warning", operation=command, error_code=error.code)
    if getattr(args, "json", False):
        _print_json(_error_payload(command, error, correlation_id))
    else:
        print(f"FAILED ({error.code})")
    return exit_code_for(error.code)


def _inventory(root: Path, settings: Settings, include_obsidian: bool = False) -> Result[VaultInventory]:
    rules = InventoryRules(
        excluded_dirs=settings.exclude,
        include_obsidian=bool(include_obsidian or settings.include_obsidian),
    )
    return scan_inventory(compose_inventory_provider(), root, rules)


def _read_frontmatter(root: Path, inventory: VaultInventory) -> tuple[tuple[VaultRelativePath, Frontmatter], ...]:
    reader = compose_note_reader(root)
    values: list[tuple[VaultRelativePath, Frontmatter]] = []
    for entry in inventory.entries:
        if entry.kind != "note":
            continue
        read = reader.read(entry.path, MAX_NOTE_BYTES)
        if isinstance(read, Ok):
            values.append((entry.path, parse_frontmatter(read.value).frontmatter))
    return tuple(values)


def _read_documents(
    root: Path, inventory: VaultInventory, parser: StructuredDocumentParser
) -> tuple[tuple[VaultRelativePath, MarkdownDocument], ...]:
    reader = compose_note_reader(root)
    documents: list[tuple[VaultRelativePath, MarkdownDocument]] = []
    for entry in inventory.entries:
        if entry.kind != "note":
            continue
        read = reader.read(entry.path, MAX_NOTE_BYTES)
        if not isinstance(read, Ok):
            continue
        parsed = parser.parse_document(entry.path, read.value)
        if isinstance(parsed, Ok):
            documents.append((entry.path, parsed.value))
    return tuple(documents)


def _inspect_payload(inventory: VaultInventory) -> dict[str, object]:
    stats = inventory.stats
    return {
        "schema_version": 1,
        "ok": True,
        "command": "vault_inspect",
        "stats": {
            "notes": stats.notes,
            "attachments": stats.attachments,
            "metadata": stats.metadata,
            "originals": stats.originals,
            "ignored": stats.ignored,
            "symlinks": stats.symlinks,
            "special": stats.special,
            "diagnostics": stats.diagnostics,
            "complete": inventory.complete,
        },
        "diagnostics": _public_diagnostics(inventory.diagnostics),
        "git": {"available": False, "head": inventory.git_head, "dirty": inventory.git_dirty},
        "error": None,
    }


def _print_inspect_text(inventory: VaultInventory) -> None:
    stats = inventory.stats
    print(f"notes: {stats.notes}")
    print(f"attachments: {stats.attachments}")
    print(f"metadata: {stats.metadata}")
    print(f"ignored: {stats.ignored}")
    print(f"diagnostics: {stats.diagnostics}")
    state = "dirty" if inventory.git_dirty else "clean" if inventory.git_head else "unknown"
    print(f"git: {(inventory.git_head or 'none')[:12]} ({state})")
    print("OK" if inventory.complete else "OK (incomplete)")


def _run_vault_inspect(args: argparse.Namespace) -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if verbose:
        sink.emit("command_started", "debug", operation="vault_inspect")
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error("vault_inspect", args, resolved.error, str(request_id), sink)
    root, _paths, settings = resolved.value
    scanned = _inventory(root, settings, bool(args.include_obsidian))
    if isinstance(scanned, Err):
        return _finish_error("vault_inspect", args, scanned.error, str(request_id), sink)
    inventory = scanned.value
    extra: dict[str, object] = {}
    if args.links:
        documents = _read_documents(root, inventory, compose_parser())
        findings = _read_frontmatter(root, inventory)
        from knot_base.domain.identity_report import classify_identities

        report = classify_identities(inventory, findings)
        identity_map = tuple(
            (finding.path, finding.note_id) for finding in report.findings if finding.note_id is not None
        )
        links = build_links_report(inventory, documents, identity_map)
        extra = {"links": links.summary}
    payload = _inspect_payload(inventory)
    payload.update(extra)
    if verbose:
        sink.emit("command_finished", "debug", operation="vault_inspect", count=len(inventory.entries))
    if args.json:
        _print_json(payload)
    else:
        _print_inspect_text(inventory)
        if args.links:
            print(f"links: {extra.get('links')}")
    return 0


def _parse_payload(
    path: VaultRelativePath,
    document: MarkdownDocument,
    note_id: NoteId | None,
    tree: DocumentTree | None,
    diagnostics: tuple[Diagnostic, ...],
) -> dict[str, object]:
    tree_payload: dict[str, object] | None = None
    if tree is not None:
        tree_payload = {
            "root_id": str(tree.root_id),
            "nodes": [
                {
                    "node_id": str(node.node_id),
                    "node_type": node.node_type,
                    "block_kind": node.block_kind,
                    "ordinal": node.ordinal,
                    "start_byte": node.span.start_byte,
                    "end_byte": node.span.end_byte,
                }
                for node in tree.nodes
            ],
            "edges": [
                {
                    "parent_id": str(edge.parent_id),
                    "child_id": str(edge.child_id),
                    "ordinal": edge.ordinal,
                }
                for edge in tree.edges
            ],
        }
    return {
        "schema_version": 1,
        "ok": True,
        "command": "vault_parse",
        "path": path.value,
        "note_id": note_id.value if note_id is not None else None,
        "parser_version": document.parser_version,
        "blocks": [
            {
                "kind": block.kind,
                "ordinal": block.ordinal,
                "start_byte": block.span.start_byte,
                "end_byte": block.span.end_byte,
            }
            for block in document.blocks
        ],
        "headings": len(document.headings),
        "inline_refs": len(document.inline_refs),
        "coverage": {
            "total_bytes": document.coverage.total_bytes,
            "covered_bytes": document.coverage.covered_bytes,
            "regions": len(document.coverage.regions),
        },
        "diagnostics": _public_diagnostics(diagnostics),
        "tree": tree_payload,
        "error": None,
    }


def _run_vault_parse(args: argparse.Namespace) -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if verbose:
        sink.emit("command_started", "debug", operation="vault_parse")
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error("vault_parse", args, resolved.error, str(request_id), sink)
    root, _paths, settings = resolved.value
    try:
        path = VaultRelativePath(args.path)
    except ValueError:
        return _finish_error("vault_parse", args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    scanned = _inventory(root, settings)
    if isinstance(scanned, Err):
        return _finish_error("vault_parse", args, scanned.error, str(request_id), sink)
    inventory = scanned.value
    if not any(entry.path.value == path.value for entry in inventory.entries):
        return _finish_error("vault_parse", args, Error("NOT_FOUND"), str(request_id), sink)
    read = compose_note_reader(root).read(path, MAX_NOTE_BYTES)
    if isinstance(read, Err):
        return _finish_error("vault_parse", args, read.error, str(request_id), sink)
    parsed = compose_parser().parse_document(path, read.value)
    if isinstance(parsed, Err):
        return _finish_error("vault_parse", args, parsed.error, str(request_id), sink)
    document = parsed.value
    from knot_base.domain.identity_report import classify_identities

    findings = _read_frontmatter(root, inventory)
    report = classify_identities(inventory, findings)
    finding = next((item for item in report.findings if item.path.value == path.value), None)
    note_id = finding.note_id if finding is not None else None
    tree = None
    if note_id is not None:
        tree = build_document_tree(document, read.value, note_id).tree
    if args.require_tree and tree is None:
        code = "UNAVAILABLE" if document.raw_size == 0 else "IDENTITY_CONFLICT"
        return _finish_error("vault_parse", args, Error(code), str(request_id), sink)
    diagnostics = document.diagnostics
    payload = _parse_payload(path, document, note_id, tree, diagnostics)
    if verbose:
        sink.emit("command_finished", "debug", operation="vault_parse", count=len(document.blocks))
    if args.json:
        _print_json(payload)
    else:
        print(f"path: {path.value}")
        print(f"note_id: {note_id.value if note_id else 'none'}")
        print(f"blocks: {len(document.blocks)}")
        print(f"headings: {len(document.headings)}")
        print(f"inline_refs: {len(document.inline_refs)}")
        print("OK")
    return 0


def _run_vault_structure(args: argparse.Namespace) -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if verbose:
        sink.emit("command_started", "debug", operation="vault_structure")
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error("vault_structure", args, resolved.error, str(request_id), sink)
    root, paths, settings = resolved.value
    scanned = _inventory(root, settings)
    if isinstance(scanned, Err):
        return _finish_error("vault_structure", args, scanned.error, str(request_id), sink)
    inventory = scanned.value
    from knot_base.runtime.paths import identify_vault

    identity = identify_vault(root)
    if isinstance(identity, Err):
        return _finish_error("vault_structure", args, identity.error, str(request_id), sink)
    store = compose_derived_store(paths, root, area="cache")
    if isinstance(store, Err):
        return _finish_error("vault_structure", args, store.error, str(request_id), sink)
    result = scan_structure(
        StructureScanRequest(
            VaultFingerprint(identity.value.fingerprint.value),
            inventory,
            compose_note_reader(root),
            compose_parser(),
            store.value,
            store.value,
            args.rebuild,
            root,
            compose_git_probe(),
        )
    )
    if isinstance(result, Err):
        return _finish_error("vault_structure", args, result.error, str(request_id), sink)
    scan = result.value
    prune_counts = None
    if args.prune:
        keep = tuple(CacheKey(record.artifact_key) for record in scan.checkpoint.completed)
        pruned = prune_structural_cache(store.value, identity.value.fingerprint, keep)
        if isinstance(pruned, Ok):
            prune_counts = {
                "deleted": pruned.value.deleted,
                "kept": pruned.value.kept,
                "bytes_freed": pruned.value.bytes_freed,
                "over_limit": pruned.value.over_limit,
            }
    diagnostics_payload = _public_diagnostics(scan.diagnostics)
    if prune_counts is not None and prune_counts["over_limit"]:
        diagnostics_payload.append(
            {
                "code": "cache_size_exceeded",
                "severity": "warning",
                "path": None,
                "start_byte": None,
                "end_byte": None,
            }
        )
    payload = {
        "schema_version": 1,
        "ok": True,
        "command": "vault_structure",
        "notes": len(scan.manifests) + scan.skipped + scan.failed,
        "parsed": scan.parsed,
        "reused": scan.reused,
        "skipped": scan.skipped,
        "failed": scan.failed,
        "diagnostics": diagnostics_payload,
        "checkpoint": {
            "completed": len(scan.checkpoint.completed),
            "failed": len(scan.checkpoint.failed),
            "inventory_digest": scan.checkpoint.inventory_digest,
        },
        "manifests": [manifest.tree_digest for manifest in scan.manifests],
        "prune": prune_counts,
        "error": None,
    }
    if verbose:
        payload["paths"] = [manifest.path.value for manifest in scan.manifests]
        sink.emit("command_finished", "debug", operation="vault_structure", count=len(scan.manifests))
    if args.json:
        _print_json(payload)
    else:
        print(f"notes: {payload['notes']}")
        print(f"parsed: {scan.parsed}")
        print(f"reused: {scan.reused}")
        print(f"skipped: {scan.skipped}")
        print(f"failed: {scan.failed}")
        print("OK")
    return 0


def _run_vault_ids(args: argparse.Namespace) -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if verbose:
        sink.emit("command_started", "debug", operation="vault_ids")
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error("vault_ids", args, resolved.error, str(request_id), sink)
    root, paths, settings = resolved.value
    scanned = _inventory(root, settings)
    if isinstance(scanned, Err):
        return _finish_error("vault_ids", args, scanned.error, str(request_id), sink)
    inventory = scanned.value
    findings = _read_frontmatter(root, inventory)
    plan = build_identity_plan(inventory, findings, id_factory=SystemIdFactory())
    if isinstance(plan, Err):
        return _finish_error("vault_ids", args, plan.error, str(request_id), sink)
    draft_set = plan.value
    drafts_written = False
    relative_dir = None
    if args.write_drafts and draft_set.drafts:
        store = compose_derived_store(paths, root, area="data")
        if isinstance(store, Err):
            return _finish_error("vault_ids", args, store.error, str(request_id), sink)
        from knot_base.runtime.paths import identify_vault

        identity = identify_vault(root)
        if isinstance(identity, Err):
            return _finish_error("vault_ids", args, identity.error, str(request_id), sink)
        published = publish_identity_drafts(
            store.value,
            identity.value.fingerprint,
            root,
            inventory,
            draft_set,
            git_probe=compose_git_probe(),
        )
        if isinstance(published, Err) and published.error.code == "STALE_REVISION":
            refreshed = _inventory(root, settings)
            if isinstance(refreshed, Ok):
                published = publish_identity_drafts(
                    store.value,
                    identity.value.fingerprint,
                    root,
                    refreshed.value,
                    draft_set,
                    git_probe=compose_git_probe(),
                )
        if isinstance(published, Err):
            return _finish_error("vault_ids", args, published.error, str(request_id), sink)
        relative_dir = published.value
        drafts_written = relative_dir is not None
    payload = {
        "schema_version": 1,
        "ok": True,
        "command": "vault_ids",
        "findings": [
            {
                "path": finding.path.value,
                "status": finding.status,
                "note_id": finding.note_id.value if finding.note_id else None,
                "keep_existing": finding.keep_existing,
            }
            for finding in draft_set.findings
        ],
        "draft_count": len(draft_set.drafts),
        "drafts_written": drafts_written,
        "drafts_relative_dir": relative_dir,
        "no_apply": True,
        "error": None,
    }
    if verbose:
        sink.emit("command_finished", "debug", operation="vault_ids", count=len(draft_set.findings))
    if args.json:
        _print_json(payload)
    else:
        for finding in draft_set.findings:
            print(f"{finding.path.value}: {finding.status}")
        print(f"drafts: {len(draft_set.drafts)}")
        print("OK")
    return 0


def _media_for(file: Path, requested: str) -> str | None:
    if requested != "auto":
        return _MEDIA_BY_NAME.get(requested)
    return _MEDIA_BY_EXTENSION.get(file.suffix.lower())


def _run_source_import(args: argparse.Namespace) -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if verbose:
        sink.emit("command_started", "debug", operation="source_import")
    media_type = _media_for(args.file, args.media_type)
    if media_type is None:
        return _finish_error("source_import", args, Error("UNAVAILABLE"), str(request_id), sink)
    raw = read_selected_file(args.file, limit=MAX_SOURCE_BYTES)
    if isinstance(raw, Err):
        return _finish_error("source_import", args, raw.error, str(request_id), sink)
    content_hash = ContentHash.of_bytes(raw.value)
    ref = SourceRef(source_id_for(content_hash, media_type), content_hash, media_type, len(raw.value))
    registry = compose_importers(compose_parser())
    imported = run_import(registry, ref, raw.value)
    if isinstance(imported, Err):
        return _finish_error("source_import", args, imported.error, str(request_id), sink)
    manifest = build_source_manifest(imported.value)
    if not args.dry_run:
        paths = discover(os.environ, Path.home())
        if isinstance(paths, Err):
            return _finish_error("source_import", args, paths.error, str(request_id), sink)
        store = compose_data_store(paths.value)
        if isinstance(store, Err):
            return _finish_error("source_import", args, store.error, str(request_id), sink)
        source_store = compose_source_store(store.value)
        staged = stage_source(source_store, raw.value, media_type)
        if isinstance(staged, Err):
            return _finish_error("source_import", args, staged.error, str(request_id), sink)
        from knot_base.domain.sources import source_manifest_key

        written = store.value.write_json(
            source_manifest_key(manifest.source_id, manifest.content_hash),
            {
                "schema_version": manifest.schema_version,
                "source_id": str(manifest.source_id),
                "content_hash": manifest.content_hash.value,
                "media_type": manifest.media_type,
                "importer_version": manifest.importer_version,
                "parser_version": manifest.parser_version,
                "block_count": manifest.block_count,
                "heading_count": manifest.heading_count,
                "manifest_digest": manifest.manifest_digest,
            },
            max_bytes=MAX_MANIFEST_JSON_BYTES,
        )
        if isinstance(written, Err):
            return _finish_error("source_import", args, written.error, str(request_id), sink)
    payload = {
        "schema_version": 1,
        "ok": True,
        "command": "source_import",
        "source": {
            "source_id": str(ref.id),
            "content_hash": ref.content_hash.value,
            "media_type": ref.media_type,
            "size": ref.size,
        },
        "blocks": len(imported.value.document.blocks),
        "headings": len(imported.value.document.headings),
        "coverage": {
            "input_bytes": imported.value.coverage.input_bytes,
            "converted_bytes": imported.value.coverage.converted_bytes,
        },
        "manifest_digest": manifest.manifest_digest,
        "dry_run": bool(args.dry_run),
        "diagnostics": _public_diagnostics(imported.value.diagnostics),
        "error": None,
    }
    if verbose:
        sink.emit("command_finished", "debug", operation="source_import", count=len(imported.value.document.blocks))
    if args.json:
        _print_json(payload)
    else:
        print(f"source: {ref.id}")
        print(f"blocks: {len(imported.value.document.blocks)}")
        print("OK")
    return 0


def _parse_endpoint(raw: str) -> Endpoint | None:
    value = raw.strip()
    if value.startswith("claim:"):
        try:
            return ClaimEndpoint("claim", ClaimId.parse(value[6:].strip().lower()))
        except ValueError:
            return None
    try:
        return NoteEndpoint("note", NoteId.parse(value.lower()))
    except ValueError:
        return None


def _endpoint_payload(endpoint: Endpoint) -> dict[str, object]:
    return {"kind": endpoint.kind, "id": endpoint.id.value}


def _anchor_payload(anchor: object) -> dict[str, object]:
    from knot_base.domain.provenance import NoteAnchor, SourceAnchor

    if isinstance(anchor, SourceAnchor):
        return {
            "kind": "source",
            "source_id": str(anchor.source_id),
            "snapshot_hash": anchor.snapshot_hash.value,
            "start": anchor.byte_span.start,
            "end": anchor.byte_span.end,
        }
    assert isinstance(anchor, NoteAnchor)
    return {
        "kind": "note",
        "note_id": anchor.note_id.value,
        "node_id": str(anchor.node_id),
        "snapshot_hash": anchor.snapshot_hash.value,
        "binding": anchor.binding,
        "start_byte": anchor.span.start_byte,
        "end_byte": anchor.span.end_byte,
    }


def _knowledge_rules(settings: Settings) -> InventoryRules:
    return InventoryRules(
        excluded_dirs=settings.exclude,
        include_obsidian=settings.include_obsidian,
    )


def _knowledge_query(args: argparse.Namespace, snapshot: KnowledgeSnapshot) -> Result[GraphQuery]:
    from knot_base.domain.knowledge import RELATION_KINDS

    kinds = tuple(args.types)
    if any(kind not in RELATION_KINDS for kind in kinds):
        return Err(Error("INVALID_ARGUMENT"))
    if (args.software is None) != (args.software_version is None):
        return Err(Error("INVALID_ARGUMENT"))
    software = (args.software, args.software_version) if args.software is not None else None
    try:
        return Ok(
            GraphQuery(
                at=Revision(snapshot.revision.value),
                kinds=kinds,
                direction=args.direction,
                as_of=args.as_of,
                observed_by=args.observed_by,
                software_version=software,
                max_depth=1 if args.knowledge_command == "neighbors" else args.max_depth,
                max_nodes=args.max_nodes,
                max_edges=args.max_edges,
            )
        )
    except ValueError:
        return Err(Error("INVALID_ARGUMENT"))


def _graph_for(snapshot: KnowledgeSnapshot) -> InMemoryKnowledgeGraph:
    return InMemoryKnowledgeGraph(
        Revision(snapshot.revision.value),
        snapshot.confirmed_relations(),
        claims=snapshot.claims,
        complete=snapshot.complete,
    )


def _path_payload(result: object) -> dict[str, object]:
    from knot_base.domain.knowledge_graph import PathResult

    assert isinstance(result, PathResult)
    return {
        "state": result.state,
        "steps": [
            {
                "relation_id": step.relation_id.value,
                "kind": step.kind,
                "source": _endpoint_payload(step.source),
                "target": _endpoint_payload(step.target),
                "direction": step.direction,
                "evidence_ids": [item.value for item in step.evidence_ids],
            }
            for step in result.steps
        ],
        "scanned_edges": result.scanned_edges,
        "visited_nodes": result.visited_nodes,
        "partial": result.partial,
    }


def _read_stdin(limit: int) -> Result[bytes]:
    payload = sys.stdin.buffer.read(limit + 1)
    if len(payload) > limit:
        return Err(Error("INVALID_ARGUMENT"))
    return Ok(payload)


def _proposal_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _proposal_constant(_value: str) -> object:
    raise ValueError("non-finite number")


def _decode_proposal_array(raw: bytes) -> Result[tuple[Relation, ...]]:
    try:
        payload = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_proposal_pairs,
            parse_constant=_proposal_constant,
        )
    except (UnicodeDecodeError, ValueError, RecursionError):
        return Err(Error("INVALID_ARGUMENT"))
    if not isinstance(payload, list) or len(payload) > 50:
        return Err(Error("INVALID_ARGUMENT"))
    relations: list[Relation] = []
    for entry in payload:
        if not isinstance(entry, dict) or entry.get("record_type") != "relation":
            return Err(Error("INVALID_ARGUMENT"))
        record = entry.get("record")
        if not isinstance(record, dict) or not isinstance(record.get("id"), str):
            return Err(Error("INVALID_ARGUMENT"))
        path = VaultRelativePath(f".knowledge/relations/{record['id']}.json")
        try:
            encoded = json.dumps(entry, ensure_ascii=False, sort_keys=True).encode("utf-8")
        except (TypeError, ValueError):
            return Err(Error("INVALID_ARGUMENT"))
        decoded = decode_record(path, encoded)
        if not isinstance(decoded, Relation):
            return Err(Error("INVALID_ARGUMENT"))
        relations.append(decoded)
    return Ok(tuple(relations))


def _legacy_previews(session: object, inventory: VaultInventory) -> tuple[list[dict[str, object]], list[Diagnostic]]:
    from knot_base.adapters.knowledge_reader import KnowledgeReadSession

    assert isinstance(session, KnowledgeReadSession)
    previews: list[dict[str, object]] = []
    diagnostics: list[Diagnostic] = []
    for entry in inventory.entries:
        if entry.kind != "metadata" or not entry.path.value.endswith(".json"):
            continue
        read = session.read(entry.path, MAX_MANIFEST_JSON_BYTES)
        if not isinstance(read, Ok):
            diagnostics.append(Diagnostic("invalid_knowledge_record", "warning", path=entry.path))
            continue
        decoded = decode_record(entry.path, read.value)
        if isinstance(decoded, LegacyView):
            previews.append(
                {
                    "path": decoded.path.value,
                    "record_type": decoded.record_type,
                    "raw_digest": decoded.raw_digest.value,
                    "proposed": [list(item) for item in decoded.proposed],
                    "missing": list(decoded.missing),
                    "retained": list(decoded.retained),
                }
            )
    return previews, diagnostics


def _temporal_digest_payload(temporal: TemporalContext) -> dict[str, object]:
    return {
        "observed_at": temporal.observed_at,
        "valid_from": temporal.valid_from,
        "valid_until": temporal.valid_until,
        "software": temporal.software,
        "version": temporal.version,
    }


def _anchor_digest_payload(anchor: object) -> dict[str, object]:
    if isinstance(anchor, SourceAnchor):
        return {
            "kind": "source",
            "source_id": str(anchor.source_id),
            "snapshot_hash": anchor.snapshot_hash.value,
            "start": anchor.byte_span.start,
            "end": anchor.byte_span.end,
            "section_label": anchor.section_label.label if anchor.section_label is not None else None,
        }
    assert isinstance(anchor, NoteAnchor)
    return {
        "kind": "note",
        "note_id": anchor.note_id.value,
        "node_id": str(anchor.node_id),
        "snapshot_hash": anchor.snapshot_hash.value,
        "start": anchor.span.start_byte,
        "end": anchor.span.end_byte,
        "start_line": anchor.span.start_line,
        "end_line": anchor.span.end_line,
        "tree_schema_version": anchor.tree_schema_version,
        "parser_version": anchor.parser_version,
        "binding": anchor.binding,
    }


def _source_origin_digest_payload(origin: object) -> dict[str, object]:
    if isinstance(origin, VaultPathOrigin):
        return {"kind": "vault_path", "path": origin.path.value}
    assert isinstance(origin, HttpOrigin)
    return {"kind": "http_uri", "uri": origin.uri}


def _graph_digest(snapshot: KnowledgeSnapshot) -> str:
    import hashlib

    material = {
        "notes": sorted(
            (
                {
                    "id": note.id.value,
                    "kind": note.kind,
                    "title": note.title,
                    "path": note.path.value,
                    "snapshot_hash": note.snapshot_hash.value,
                    "aliases": list(note.aliases),
                }
                for note in snapshot.notes
            ),
            key=lambda item: str(item["id"]),
        ),
        "claims": sorted(
            (
                {
                    "id": claim.id.value,
                    "note_id": claim.note_id.value,
                    "statement": claim.statement,
                    "origin": claim.origin,
                    "epistemic_status": claim.epistemic_status,
                    "evidence_ids": [item.value for item in claim.evidence_ids],
                    "temporal": _temporal_digest_payload(claim.temporal),
                    "publication": {
                        "state": claim.publication.state,
                        "decision_id": (
                            claim.publication.decision_id.value if claim.publication.decision_id is not None else None
                        ),
                    },
                }
                for claim in snapshot.claims
            ),
            key=lambda item: str(item["id"]),
        ),
        "relations": sorted(
            (
                {
                    "id": relation.id.value,
                    "source": _endpoint_payload(relation.source),
                    "target": _endpoint_payload(relation.target),
                    "kind": relation.kind,
                    "status": relation.status,
                    "epistemic_status": relation.epistemic_status,
                    "evidence_ids": [item.value for item in relation.evidence_ids],
                    "temporal": _temporal_digest_payload(relation.temporal),
                    "publication": {
                        "state": relation.publication.state,
                        "decision_id": (
                            relation.publication.decision_id.value
                            if relation.publication.decision_id is not None
                            else None
                        ),
                    },
                }
                for relation in snapshot.relations
            ),
            key=lambda item: str(item["id"]),
        ),
        "evidence": sorted(
            (
                {
                    "id": item.id.value,
                    "anchor": _anchor_digest_payload(item.anchor),
                    "excerpt_hash": item.excerpt_hash.value,
                    "attribution": item.attribution,
                    "confidence": item.confidence,
                    "temporal": _temporal_digest_payload(item.temporal),
                    "attachments": [path.value for path in item.attachments],
                }
                for item in snapshot.evidence
            ),
            key=lambda item: str(item["id"]),
        ),
        "decisions": sorted(
            (
                {
                    "id": item.id.value,
                    "subject_kind": item.subject_kind,
                    "subject_id": str(item.subject_id),
                    "subject_digest": item.subject_digest.value,
                    "evidence_digests": [
                        {"id": digest.id.value, "digest": digest.digest.value} for digest in item.evidence_digests
                    ],
                    "endpoint_claim_digests": [
                        {"id": digest.id.value, "digest": digest.digest.value} for digest in item.endpoint_claim_digests
                    ],
                    "outcome": item.outcome,
                    "decided_at": item.decided_at,
                    "actor_label": item.actor_label,
                    "rationale": item.rationale,
                }
                for item in snapshot.decisions
            ),
            key=lambda item: str(item["id"]),
        ),
        "sources": sorted(
            (
                {
                    "id": str(item.ref.id),
                    "content_hash": item.ref.content_hash.value,
                    "media_type": item.ref.media_type,
                    "size": item.ref.size,
                    "origin": _source_origin_digest_payload(item.origin),
                    "archive_path": item.archive_path.value if item.archive_path is not None else None,
                    "attribution": item.attribution,
                    "observed_at": item.observed_at,
                }
                for item in snapshot.sources
            ),
            key=lambda item: str(item["id"]),
        ),
        "transformations": sorted(
            (
                {
                    "id": item.id.value,
                    "inputs": [evidence.value for evidence in item.inputs],
                    "outputs": [evidence.value for evidence in item.outputs],
                    "operation": item.operation,
                    "decision_id": item.decision_id.value if item.decision_id is not None else None,
                }
                for item in snapshot.transformations
            ),
            key=lambda item: str(item["id"]),
        ),
        "events": sorted(
            (
                {
                    "id": item.id.value,
                    "event_kind": item.event_kind,
                    "subject_kind": item.subject_kind,
                    "subject_id": str(item.subject_id),
                    "occurred_at": item.occurred_at,
                    "evidence_ids": [evidence.value for evidence in item.evidence_ids],
                    "transformation_id": (item.transformation_id.value if item.transformation_id is not None else None),
                    "decision_id": item.decision_id.value if item.decision_id is not None else None,
                }
                for item in snapshot.events
            ),
            key=lambda item: str(item["id"]),
        ),
        "trails": sorted(
            (
                {
                    "note_id": trail.note_id.value,
                    "steps": [
                        {
                            "target_note_id": step.target_note_id.value,
                            "explanation": step.explanation,
                            "evidence_ids": [evidence.value for evidence in step.evidence_ids],
                        }
                        for step in trail.steps
                    ],
                }
                for trail in snapshot.trails
            ),
            key=lambda item: str(item["note_id"]),
        ),
        "aliases": sorted(
            ({"note_id": alias.note_id.value, "label": alias.label} for alias in snapshot.aliases),
            key=lambda item: (str(item["note_id"]), str(item["label"])),
        ),
        "policies": list(snapshot.policies),
        "classifications": sorted((item.kind, item.identifier, item.state) for item in snapshot.classifications),
        "diagnostics": sorted((item.code, item.severity, item.subject_ref or "") for item in snapshot.diagnostics),
    }
    encoded = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


_RETRIEVAL_LEVELS: dict[str, RetrievalLevel] = {
    "l0": "L0_DIRECT",
    "l1": "L1_STRUCTURAL",
    "l2": "L2_REASONING",
    "l3": "L3_DEEP",
}


def _view_payload(view: RetrievalSnapshot) -> dict[str, object]:
    return {
        "revision": view.revision,
        "generation": view.generation,
        "notes": view.coverage.notes,
        "units": view.coverage.units,
        "partial": view.coverage.partial,
        "coverage_reasons": list(view.coverage.reasons),
    }


def _citation_payload(view: RetrievalSnapshot, citation: object) -> dict[str, object]:
    from knot_base.domain.retrieval_index import VerifiedCitation

    assert isinstance(citation, VerifiedCitation)
    origin = view.source_raw(citation.source_locator.source_id) if citation.source_locator is not None else None
    return {
        "note_id": citation.note_id.value,
        "note_hash": citation.note_hash.value,
        "path": citation.path.value,
        "node_id": str(citation.node_id),
        "start_byte": citation.span.start_byte,
        "end_byte": citation.span.end_byte,
        "start_line": citation.span.start_line,
        "end_line": citation.span.end_line,
        "heading_path": list(citation.heading_path),
        "result_type": citation.result_type,
        "origin": citation.origin,
        "source_locator": None
        if citation.source_locator is None
        else {
            "source_id": citation.source_locator.source_id,
            "snapshot_hash": citation.source_locator.snapshot_hash.value,
            "start_byte": citation.source_locator.start_byte,
            "end_byte": citation.source_locator.end_byte,
        },
        "original_available": origin is not None,
    }


def _source_block_coverage(
    root: Path,
    paths: object,
    settings: object,
    view: RetrievalSnapshot,
    note_ids: Sequence[object],
) -> list[dict[str, object]]:
    from knot_base.adapters.portable_cache import GitCheckoutCacheStore
    from knot_base.application.cache_workflow import read_protected_stats
    from knot_base.domain.identity import NoteId
    from knot_base.runtime.paths import XdgPaths
    from knot_base.runtime.settings import Settings

    if not isinstance(paths, XdgPaths) or not isinstance(settings, Settings):
        return []
    cache = None
    scope_id = settings.cache_scope_id
    if settings.cache_checkout is not None and scope_id is not None:
        store = GitCheckoutCacheStore(settings.cache_checkout, root, paths)
        if isinstance(store.validate(), Ok):
            cache = store
    ordered: list[NoteId] = []
    for value in note_ids:
        if isinstance(value, NoteId) and value not in ordered:
            ordered.append(value)
    rows: list[dict[str, object]] = []
    for note_id in ordered[:20]:
        outcome = read_protected_stats(
            cache,
            view,
            note_id,
            scope_id=scope_id or "",
            include_obsidian=bool(settings.include_obsidian),
        )
        if isinstance(outcome, Err):
            rows.append({"note_id": note_id.value, "error": outcome.error.code})
            continue
        stats, source = outcome.value
        rows.append(
            {
                "note_id": note_id.value,
                "counts": dict(stats.counts),
                "bytes": dict(stats.bytes_by_kind),
                "complete": stats.complete,
                "source": source,
            }
        )
    return rows


def _search_payload(view: RetrievalSnapshot, response: object) -> dict[str, object]:
    from knot_base.domain.knowledge_codec import KNOWLEDGE_SCHEMA_VERSION
    from knot_base.domain.retrieval_index import RETRIEVAL_INDEX_SCHEMA_VERSION, SearchResponse
    from knot_base.domain.structure import DOCUMENT_SCHEMA_VERSION

    assert isinstance(response, SearchResponse)
    payload: dict[str, object] = {
        "revision": response.revision,
        "generation": response.generation,
        "requested_level": response.requested_level,
        "effective_level": response.effective_level,
        "partial": response.partial,
        "feeds": list(response.feeds),
        "diagnostics": sorted(set(response.diagnostics) | set(response.result.diagnostics)),
        "status": "abstained" if response.result.abstained else "ok",
        "hits": [
            {
                "rank": hit.candidate.rank,
                "score": hit.candidate.score,
                "method": hit.candidate.path,
                "result_type": hit.candidate.result_type,
                "origin": hit.candidate.origin,
                "contributions": [
                    {
                        "feed": contribution.feed,
                        "rank": contribution.rank,
                        "weight": f"{contribution.weight_numerator}/{contribution.weight_denominator}",
                    }
                    for contribution in hit.contributions
                ],
                "citation": _citation_payload(view, hit.citation),
            }
            for hit in response.hits
        ],
        "exploratory": [
            {
                "rank": candidate.rank,
                "note_id": candidate.note_id.value,
                "note_hash": candidate.note_content_hash.value,
                "node_id": str(candidate.node_id),
                "start_byte": candidate.span.start_byte,
                "end_byte": candidate.span.end_byte,
                "score": candidate.score,
                "method": candidate.path,
                "origin": candidate.origin,
            }
            for candidate in response.exploratory
        ],
        "coverage": {
            "notes": len(view.notes),
            "documents": len(view.knowledge.notes),
            "trees": len(view.trees),
            "tree_schema_version": DOCUMENT_SCHEMA_VERSION,
            "graph_relations": len(view.knowledge.confirmed_relations()),
            "graph_schema_version": KNOWLEDGE_SCHEMA_VERSION,
            "index_schema_version": RETRIEVAL_INDEX_SCHEMA_VERSION,
            "units": len(view.units),
            "complete": view.coverage.complete,
            "reasons": list(view.coverage.reasons),
        },
        "context": None,
    }
    selection = response.context
    if selection is not None:
        payload["context"] = {
            "status": "budget_exhausted" if selection.bundle.abstained else "ok",
            "used_tokens": selection.bundle.used_tokens,
            "used_bytes": selection.bundle.used_bytes,
            "used_characters": selection.bundle.used_characters,
            "budget_tokens": selection.bundle.budget.max_tokens,
            "segments": [
                {
                    "ordinal": record.ordinal,
                    "reason": record.reason,
                    "citation": _citation_payload(view, record.citation),
                }
                for record in selection.records
            ],
            "rendered": selection.rendered,
        }
    return payload


def _print_search_text(view: RetrievalSnapshot, response: object) -> None:
    from knot_base.domain.retrieval_index import SearchResponse

    assert isinstance(response, SearchResponse)
    print(
        f"revision: {response.revision}  generation: {response.generation}  "
        f"effective: {response.effective_level}  status: {'abstained' if response.result.abstained else 'ok'}"
    )
    if response.diagnostics:
        print("diagnostics: " + ", ".join(response.diagnostics))
    for hit in response.hits:
        raw = view.raw(hit.candidate.note_id) or b""
        text = raw[hit.candidate.span.start_byte : hit.candidate.span.end_byte].decode("utf-8", errors="replace")
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
        heading = " / ".join(hit.citation.heading_path)
        print(
            f"{hit.candidate.rank}. {hit.citation.path.value}"
            f" [{hit.candidate.note_id.value}]"
            f" {hit.candidate.span.start_byte}:{hit.candidate.span.end_byte}"
            f" ({hit.candidate.path})"
        )
        if heading:
            print(f"   section: {heading}")
        if first_line:
            print(f"   {first_line[:200]}")
    if response.context is not None and response.context.bundle.abstained:
        print("context: BUDGET_EXHAUSTED")
    elif response.context is not None:
        print(
            f"context: {response.context.bundle.used_tokens} estimated tokens, {len(response.context.records)} segments"
        )
        if response.context.rendered:
            print("--- context ---")
            print(response.context.rendered)
            print("--- end context ---")


def _run_index_build(args: argparse.Namespace) -> int:
    command = "index_refresh" if getattr(args, "index_command", None) == "refresh" else "index_build"
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if args.dense == "off" and args.dense_variant != "heading-leaf-v1":
        return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error(command, args, resolved.error, str(request_id), sink)
    root, paths, settings = resolved.value
    session = compose_knowledge_reader(root)
    opened = session.open()
    if isinstance(opened, Err):
        return _finish_error(command, args, opened.error, str(request_id), sink)
    try:
        rules = _knowledge_rules(settings)
        scanned = session.scan(rules)
        if isinstance(scanned, Err):
            return _finish_error(command, args, scanned.error, str(request_id), sink)
        snapshot = load_knowledge_snapshot(
            scanned.value, session, compose_parser(), session=session, rules=rules, retrieval=True
        )
        if isinstance(snapshot, Err):
            return _finish_error(command, args, snapshot.error, str(request_id), sink)
        view_result = build_retrieval_snapshot(snapshot.value)
        if isinstance(view_result, Err):
            return _finish_error(command, args, view_result.error, str(request_id), sink)
        view = view_result.value
        index_result = compose_retrieval_index(paths, root)
        if isinstance(index_result, Err):
            return _finish_error(command, args, index_result.error, str(request_id), sink)
        expected = snapshot.value.revision

        def revalidate() -> Result[None]:
            second = session.scan(rules)
            if isinstance(second, Err):
                return second
            fresh = load_knowledge_snapshot(second.value, session, compose_parser(), session=session, rules=rules)
            if isinstance(fresh, Err):
                return fresh
            if fresh.value.revision != expected:
                return Err(Error("STALE_REVISION"))
            return Ok(None)

        built = index_result.value.build(
            revision=view.revision,
            generation=view.generation,
            units=view.units,
            coverage=view.coverage,
            tags_by_note={meta.note_id: meta.tags for meta in view.notes},
            rebuild=bool(getattr(args, "rebuild", False)),
            revalidate=revalidate,
        )
        if isinstance(built, Err):
            if built.error.code in {"BUSY", "RECOVERY_REQUIRED", "STALE_REVISION", "INVALID_ARGUMENT", "UNSAFE_PATH"}:
                sink.emit("retrieval_index_unavailable", "warning", operation="index", error_code=built.error.code)
            return _finish_error(command, args, built.error, str(request_id), sink)
        summary = built.value
        result = {
            "generation": summary.generation,
            "revision": summary.revision,
            "backend": summary.backend,
            "added": summary.added,
            "updated": summary.updated,
            "removed": summary.removed,
            "unchanged": summary.unchanged,
            "units": summary.units,
            "scanned": summary.scanned,
            "reason": summary.reason,
            "durability_uncertain": summary.durability_uncertain,
            "rebuilt": summary.rebuilt,
            "partial": summary.coverage.partial,
            "coverage_reasons": list(summary.coverage.reasons),
            "elapsed_ms": summary.elapsed_ms,
            "dense": "OFF" if args.dense == "off" else "NOT TESTED",
        }
        if args.dense == "local":
            sink.emit("semantic_fallback", "warning", operation="index", count=1)
        checked = session.validate_root()
        if isinstance(checked, Err):
            return _finish_error(command, args, checked.error, str(request_id), sink)
        if verbose:
            sink.emit(
                "retrieval_index_published",
                "info",
                operation="index",
                count=summary.units,
                elapsed_ms=summary.elapsed_ms,
            )
        if args.json:
            _print_json(
                {
                    "schema_version": 1,
                    "ok": True,
                    "command": command,
                    "result": result,
                    "error": None,
                }
            )
        else:
            for key, value in result.items():
                print(f"{key}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")
        return 0
    finally:
        session.close()


def _dense_source(paths: object, view: RetrievalSnapshot) -> object | None:
    """Compose dense retrieval only when a qualified profile and vectors exist.

    No model runtime ships in this slice, so the honest default is ``None`` and the caller
    reports ``SEMANTIC_UNAVAILABLE``. A fake provider is exercised in tests.
    """

    return None


def _run_search(args: argparse.Namespace) -> int:
    command = "search"
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    started = time.monotonic()
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error(command, args, resolved.error, str(request_id), sink)
    root, paths, settings = resolved.value
    note = None
    if args.note is not None:
        try:
            note = NoteId.parse(args.note.lower())
        except ValueError:
            return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    origin = None
    if args.origin is not None:
        try:
            origin = NoteId.parse(args.origin.lower())
        except ValueError:
            return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    relative = None
    if args.path is not None:
        try:
            relative = VaultRelativePath(args.path)
        except ValueError:
            return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    try:
        options = SearchOptions(
            query=args.query,
            limit=args.limit,
            level=_RETRIEVAL_LEVELS[args.level],
            note=note,
            path=relative,
            source_id=args.source,
            heading=args.heading,
            tag=args.tag,
            origin=origin,
            graph=bool(args.graph),
            dense=args.dense,
            dense_variant=args.dense_variant,
            context_tokens=args.context_tokens,
        )
    except ValueError:
        return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    session = compose_knowledge_reader(root)
    opened = session.open()
    if isinstance(opened, Err):
        return _finish_error(command, args, opened.error, str(request_id), sink)
    try:
        rules = _knowledge_rules(settings)
        scanned = session.scan(rules)
        if isinstance(scanned, Err):
            return _finish_error(command, args, scanned.error, str(request_id), sink)
        snapshot = load_knowledge_snapshot(
            scanned.value, session, compose_parser(), session=session, rules=rules, retrieval=True
        )
        if isinstance(snapshot, Err):
            return _finish_error(command, args, snapshot.error, str(request_id), sink)
        view_result = build_retrieval_snapshot(snapshot.value)
        if isinstance(view_result, Err):
            return _finish_error(command, args, view_result.error, str(request_id), sink)
        view = view_result.value
        if verbose:
            sink.emit("retrieval_snapshot_ready", "debug", operation="search", count=len(view.units))
        index_result = compose_retrieval_index(paths, root)
        if isinstance(index_result, Err):
            return _finish_error(command, args, index_result.error, str(request_id), sink)
        index = index_result.value
        dense = _dense_source(paths, view) if args.dense == "local" else None
        queries = RetrievalQueries(
            view,
            index,
            graph=_graph_for(snapshot.value),
            context=BudgetedContextBuilder(view),
            dense=dense,  # type: ignore[arg-type]
        )
        request = RetrievalRequest(
            query=args.query,
            limit=args.limit,
            at=view.revision,
            level=_RETRIEVAL_LEVELS[args.level],
        )
        response = queries.search(request, options)
        if isinstance(response, Err):
            if response.error.code == "NOT_FOUND":
                print(
                    "FAILED (NOT_FOUND): build the local index first with `kb index build --vault ...`",
                    file=sys.stderr,
                )
            return _finish_error(command, args, response.error, str(request_id), sink)
        state = response.value
        checked = session.validate_root()
        if isinstance(checked, Err):
            return _finish_error(command, args, checked.error, str(request_id), sink)
        if verbose:
            sink.emit(
                "retrieval_level_selected",
                "debug",
                operation="search",
                count=1,
            )
            if state.context is not None:
                sink.emit("context_selected", "debug", operation="search", count=len(state.context.records))
            sink.emit(
                "retrieval_completed",
                "info",
                operation="search",
                count=len(state.hits),
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )
        if args.json:
            result = _search_payload(view, state)
            result["model"] = {
                "dense": "OFF" if args.dense == "off" else "UNAVAILABLE",
                "generative": "DISABLED",
            }
            cited = [hit.citation.note_id for hit in state.hits]
            if state.context is not None:
                cited.extend(record.citation.note_id for record in state.context.records)
            result["source_block_coverage"] = _source_block_coverage(root, paths, settings, view, cited)
            _print_json(
                {
                    "schema_version": 1,
                    "ok": True,
                    "command": command,
                    "result": result,
                    "error": None,
                }
            )
        else:
            _print_search_text(view, state)
        return 0
    finally:
        session.close()


def _compile_request(args: argparse.Namespace) -> Result[CompilationInput]:
    if (args.note is None) == (args.source is None):
        return Err(Error("INVALID_ARGUMENT"))
    if args.source is not None:
        if args.identity != "continue":
            return Err(Error("INVALID_ARGUMENT"))
        return Ok(StagedSource(SourceId(args.source)))
    try:
        note_id = NoteId.parse(args.note.lower())
    except (ValueError, AttributeError):
        return Err(Error("INVALID_ARGUMENT"))
    return Ok(ExistingArticle(note_id, args.identity))


def _inference_payload(preview: object) -> dict[str, object]:
    attempts = getattr(preview, "attempts", ())
    budget = getattr(preview, "budget", None)
    return {
        "profile": getattr(preview, "profile", None),
        "model": getattr(preview, "model", None),
        "model_revision": getattr(preview, "model_revision", None),
        "endpoint": getattr(preview, "endpoint", None),
        "attempts": [
            {
                "ordinal": attempt.ordinal,
                "digest": attempt.digest.value,
                "source_refs": list(attempt.source_refs),
                "redaction_count": attempt.redaction_count,
                "max_output_tokens": attempt.max_output_tokens,
                "body_bytes": len(attempt.body),
            }
            for attempt in attempts
        ],
        "budget": {
            "max_requests": budget.max_requests if budget is not None else 0,
            "max_input_bytes": budget.max_input_bytes if budget is not None else 0,
            "max_output_tokens": budget.max_output_tokens if budget is not None else 0,
            "max_cost_micros": budget.max_cost_micros if budget is not None else 0,
        }
        if budget is not None
        else None,
    }


def _operation_payload(operation: object) -> dict[str, object]:
    kind = getattr(operation, "kind", "unknown")
    note_id = getattr(operation, "note_id", None)
    if note_id is None:
        note_id = getattr(operation, "expected_note_id", None)
    if note_id is None:
        note_id = getattr(operation, "source_note_id", None)
    target = getattr(operation, "target", None)
    return {
        "kind": kind,
        "artifact": getattr(operation, "artifact", None),
        "target": getattr(target, "value", None),
        "note_id": str(note_id) if note_id is not None else None,
    }


def _stage_payload(outcome: DraftOutcome) -> dict[str, object]:
    report = outcome.report
    version = outcome.version
    change = outcome.change
    return {
        "status": outcome.status,
        "coverage": report_to_payload(report),
        "proposal_id": str(version.proposal_id) if version is not None else None,
        "version": version.revision_number if version is not None else None,
        "digest": version.digest.value if version is not None else None,
        "operations": [_operation_payload(operation) for operation in change.operations] if change is not None else [],
        "diagnostics": [
            {"code": issue.code, "severity": issue.severity, "subject_ref": issue.subject_ref}
            for issue in report.issues
        ],
    }


def _run_compile_show(args: argparse.Namespace) -> int:
    command = "compile_show"
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if (args.report or args.note is not None) and not args.json:
        return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    if args.report and args.note is not None:
        return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error(command, args, resolved.error, str(request_id), sink)
    root, paths, _settings = resolved.value
    reader = compose_compiler_reader(paths, root)
    if isinstance(reader, Err):
        return _finish_error(command, args, reader.error, str(request_id), sink)
    cache = CompilerCache(None, reader.value)
    proposal = ProposalId(args.proposal)
    draft = load_compiler_draft(cache, proposal, args.version)
    if isinstance(draft, Err):
        return _finish_error(command, args, draft.error, str(request_id), sink)
    loaded = draft.value
    applicability = "unknown"
    probe = compose_git_probe().probe(root)
    checkout_now = identify_vault(root)
    if isinstance(probe, Ok) and probe.value.available and isinstance(checkout_now, Ok):
        if probe.value.head == loaded.envelope.change.git_head:
            applicability = (
                "current" if checkout_now.value.fingerprint == loaded.envelope.checkout_binding.fingerprint else "stale"
            )
        else:
            applicability = "stale"
    if args.note is not None:
        try:
            note_id = NoteId.parse(args.note.lower())
        except (ValueError, AttributeError):
            return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
        note = draft_note(cache, loaded, note_id)
        if isinstance(note, Err):
            return _finish_error(command, args, note.error, str(request_id), sink)
        path, role, content = note.value
        try:
            markdown = content.decode("utf-8")
        except UnicodeDecodeError:
            return _finish_error(command, args, Error("IO_FAILURE"), str(request_id), sink)
        _print_json(
            {
                "schema_version": 1,
                "ok": True,
                "command": command,
                "result": {
                    "note_id": str(note_id),
                    "path": path.value,
                    "role": role,
                    "content_hash": ContentHash.of_bytes(content).value,
                    "markdown": markdown,
                    "synthetic": loaded.envelope.synthetic,
                },
                "error": None,
            }
        )
        return 0
    if args.report:
        _print_json(
            {
                "schema_version": 1,
                "ok": True,
                "command": command,
                "result": {
                    "report": report_to_payload(loaded.report),
                    "synthetic": loaded.envelope.synthetic,
                },
                "error": None,
            }
        )
        return 0
    payload = {
        "schema_version": 1,
        "ok": True,
        "command": command,
        "result": {
            "status": "draft",
            "proposal_id": str(loaded.envelope.version.proposal_id),
            "version": loaded.envelope.version.revision_number,
            "digest": loaded.envelope.version.digest.value,
            "synthetic": loaded.envelope.synthetic,
            "applicability": applicability,
            "checkout_fingerprint": loaded.envelope.checkout_binding.fingerprint.value,
            "retrieval_generation": loaded.envelope.retrieval_generation,
            "coverage_status": loaded.report.status,
            "operations": [_operation_payload(operation) for operation in loaded.envelope.change.operations],
            "warning_count": sum(1 for issue in loaded.report.issues if issue.severity == "warning"),
        },
        "error": None,
    }
    if args.json:
        _print_json(payload)
    else:
        print(f"proposal: {loaded.envelope.version.proposal_id}")
        print(f"version: {loaded.envelope.version.revision_number}")
        print(f"digest: {loaded.envelope.version.digest.value}")
        print(f"coverage: {loaded.report.status}")
        print(f"synthetic: {loaded.envelope.synthetic}")
        for operation in loaded.envelope.change.operations:
            item = _operation_payload(operation)
            print(f"operation: {item['kind']} {item['target']} {item['note_id']}")
    return 0


def _run_compile(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.compile_command == "show":
        return _run_compile_show(args)
    if args.compile_command not in {"preview", "stage"}:
        parser.error("compile requires a subcommand")
    command = f"compile_{args.compile_command}"
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    request_result = _compile_request(args)
    if isinstance(request_result, Err):
        return _finish_error(command, args, request_result.error, str(request_id), sink)
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error(command, args, resolved.error, str(request_id), sink)
    root, paths, settings = resolved.value
    provider = None
    profile = None
    secret = None
    if args.provider != "offline":
        profile = settings.compiler_inference
        if profile is None or profile.name != args.provider:
            return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
        secret = os.environ.get(profile.credential_env) if profile.credential_env else None
        if profile.name == "deepseek" and not secret:
            return _finish_error(command, args, Error("UNAVAILABLE"), str(request_id), sink)
        provider = compose_llm(profile, secret)
    if (args.offline or args.no_llm) and args.provider != "offline":
        return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    if args.max_cost is not None:
        if args.max_cost < 0:
            return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
        if args.max_cost > 0:
            return _finish_error(command, args, Error("UNAVAILABLE"), str(request_id), sink)
    consents: list[ContentHash] = []
    if args.compile_command == "stage":
        for raw in args.consent:
            try:
                consents.append(ContentHash(raw.lower()))
            except (ValueError, AttributeError):
                return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    session = compose_knowledge_reader(root)
    opened = session.open()
    if isinstance(opened, Err):
        return _finish_error(command, args, opened.error, str(request_id), sink)
    try:
        rules = _knowledge_rules(settings)
        scanned = session.scan(rules)
        if isinstance(scanned, Err):
            return _finish_error(command, args, scanned.error, str(request_id), sink)
        snapshot = load_knowledge_snapshot(
            scanned.value, session, compose_parser(), session=session, rules=rules, retrieval=True
        )
        if isinstance(snapshot, Err):
            return _finish_error(command, args, snapshot.error, str(request_id), sink)
        view_result = build_retrieval_snapshot(snapshot.value)
        if isinstance(view_result, Err):
            return _finish_error(command, args, view_result.error, str(request_id), sink)
        view = view_result.value
        index_result = compose_retrieval_index(paths, root)
        if isinstance(index_result, Err):
            return _finish_error(command, args, index_result.error, str(request_id), sink)
        index = index_result.value
        if not index.exists():
            print(
                "FAILED (NOT_FOUND): build the local index first with `kb index build --vault ...`",
                file=sys.stderr,
            )
            return _finish_error(command, args, Error("NOT_FOUND"), str(request_id), sink)
        git_state = compose_git_probe().probe(root)
        if isinstance(git_state, Err):
            return _finish_error(command, args, git_state.error, str(request_id), sink)
        if not git_state.value.available or git_state.value.head is None:
            return _finish_error(command, args, Error("UNAVAILABLE"), str(request_id), sink)
        checkout = identify_vault(root)
        if isinstance(checkout, Err):
            return _finish_error(command, args, checkout.error, str(request_id), sink)
        from knot_base.domain.changes import CheckoutBinding

        checkout_binding = CheckoutBinding(
            checkout.value.fingerprint,
            checkout.value.device,
            checkout.value.inode,
        )
        if args.compile_command == "stage":
            cache_result = compose_compiler_cache(paths, root)
            if isinstance(cache_result, Err):
                return _finish_error(command, args, cache_result.error, str(request_id), sink)
            store, derived_reader = cache_result.value
            cache = CompilerCache(store, derived_reader)
        else:
            reader_result = compose_compiler_reader(paths, root)
            if isinstance(reader_result, Err):
                return _finish_error(command, args, reader_result.error, str(request_id), sink)
            derived_reader = reader_result.value
            cache = CompilerCache(None, derived_reader)
        source_reader = compose_source_reader(derived_reader)
        parser_adapter = compose_parser()

        def _index_ready() -> Result[None]:
            generation = index.generation()
            if isinstance(generation, Err):
                return generation
            if generation.value != view.generation:
                return Err(Error("STALE_REVISION"))
            return Ok(None)

        search = RetrievalQueries(
            view,
            index,
            graph=_graph_for(snapshot.value) if args.graph else None,
            context=BudgetedContextBuilder(view),
        )
        service = CompilerService(
            view,
            parser_adapter,
            session,
            source_reader,
            compose_importers(parser_adapter),
            search,
            cache,
            git_head=git_state.value.head,
            checkout_binding=checkout_binding,
            limits=CompilationLimits(),
            profile=profile,
            provider=provider,
            secret=secret,
            allow_graph=bool(args.graph),
            readiness=_index_ready,
        )
        if args.compile_command == "preview":
            preview = service.preview(request_result.value, use_inference=provider is not None)
            if isinstance(preview, Err):
                return _finish_error(command, args, preview.error, str(request_id), sink)
            summary = preview.value
            payload = {
                "status": "preview",
                "synthetic": bool(args.synthetic),
                "revision": summary.revision,
                "generation": summary.generation,
                "subject_ref": summary.subject_ref,
                "snapshot_key": str(summary.snapshot_key),
                "complete": summary.complete,
                "topic_count": summary.topic_count,
                "grounded_count": summary.grounded_count,
                "actions": dict(summary.action_counts),
                "new_notes": summary.new_notes,
                "diagnostics": list(summary.diagnostics),
                "inference": _inference_payload(summary.inference) if summary.inference is not None else None,
            }
            if args.json:
                _print_json({"schema_version": 1, "ok": True, "command": command, "result": payload, "error": None})
            else:
                for key in (
                    "status",
                    "revision",
                    "generation",
                    "complete",
                    "topic_count",
                    "grounded_count",
                    "new_notes",
                ):
                    print(f"{key}: {json.dumps(payload[key], ensure_ascii=False)}")
                print(f"actions: {json.dumps(payload['actions'], sort_keys=True)}")
                if payload["inference"] is not None:
                    print("inference: prepared (no request sent)")
            return 0
        outcome = service.stage(
            request_result.value,
            tuple(consents),
            use_inference=provider is not None,
            synthetic=bool(args.synthetic),
        )
        if isinstance(outcome, Err):
            return _finish_error(command, args, outcome.error, str(request_id), sink)
        payload = _stage_payload(outcome.value)
        payload["synthetic"] = bool(args.synthetic)
        payload["revision"] = view.revision
        payload["generation"] = view.generation
        if args.json:
            _print_json({"schema_version": 1, "ok": True, "command": command, "result": payload, "error": None})
        else:
            print(f"status: {outcome.value.status}")
            print(f"coverage: {outcome.value.report.status}")
            if outcome.value.version is not None:
                print(f"proposal: {outcome.value.version.proposal_id}")
                print(f"version: {outcome.value.version.revision_number}")
                print(f"digest: {outcome.value.version.digest.value}")
            for issue in outcome.value.report.issues:
                print(f"diagnostic: {issue.code} ({issue.severity})")
        return 0
    finally:
        session.close()


def _run_graph(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.graph_command != "path":
        parser.error("graph requires a subcommand")
    command = "graph_path"
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    from knot_base.domain.knowledge import RELATION_KINDS

    if any(kind not in RELATION_KINDS for kind in args.kinds):
        return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    source = _parse_endpoint(args.from_endpoint)
    target = _parse_endpoint(args.to_endpoint)
    if source is None or target is None:
        return _finish_error(command, args, Error("NOT_FOUND"), str(request_id), sink)
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error(command, args, resolved.error, str(request_id), sink)
    root, _paths, settings = resolved.value
    session = compose_knowledge_reader(root)
    opened = session.open()
    if isinstance(opened, Err):
        return _finish_error(command, args, opened.error, str(request_id), sink)
    try:
        rules = _knowledge_rules(settings)
        scanned = session.scan(rules)
        if isinstance(scanned, Err):
            return _finish_error(command, args, scanned.error, str(request_id), sink)
        snapshot = load_knowledge_snapshot(scanned.value, session, compose_parser(), session=session, rules=rules)
        if isinstance(snapshot, Err):
            return _finish_error(command, args, snapshot.error, str(request_id), sink)
        graph = _graph_for(snapshot.value)
        outcome = bounded_path(
            graph,
            source,
            target,
            Revision(snapshot.value.revision.value),
            kinds=tuple(args.kinds),
            direction=args.direction,
            max_depth=max(0, min(4, args.max_hops)),
            as_of=args.as_of,
        )
        if isinstance(outcome, Err):
            return _finish_error(command, args, outcome.error, str(request_id), sink)
        checked = session.validate_root()
        if isinstance(checked, Err):
            return _finish_error(command, args, checked.error, str(request_id), sink)
        result = _path_payload(outcome.value)
        if verbose:
            sink.emit("retrieval_graph_query", "debug", operation="graph", count=outcome.value.scanned_edges)
            if outcome.value.state in {"budget_exhausted", "incomplete_snapshot"}:
                sink.emit("knowledge_query_incomplete", "warning", operation="graph", count=1)
        if args.json:
            _print_json(
                {
                    "schema_version": 1,
                    "ok": True,
                    "command": command,
                    "result": result,
                    "error": None,
                }
            )
        else:
            for key, value in result.items():
                print(f"{key}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")
        return 0
    finally:
        session.close()


def _run_knowledge(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    command = args.knowledge_command
    if command is None:
        parser.error("knowledge requires a subcommand")
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    started = time.monotonic()
    if verbose:
        sink.emit("command_started", "debug", operation="knowledge")
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error("knowledge", args, resolved.error, str(request_id), sink)
    root, _paths, settings = resolved.value
    session = compose_knowledge_reader(root)
    opened = session.open()
    if isinstance(opened, Err):
        return _finish_error("knowledge", args, opened.error, str(request_id), sink)
    try:
        rules = _knowledge_rules(settings)
        scanned = session.scan(rules)
        if isinstance(scanned, Err):
            return _finish_error("knowledge", args, scanned.error, str(request_id), sink)
        inventory = scanned.value
        snapshot = load_knowledge_snapshot(
            inventory,
            session,
            compose_parser(),
            session=session,
            rules=rules,
        )
        if isinstance(snapshot, Err):
            return _finish_error("knowledge", args, snapshot.error, str(request_id), sink)
        state = snapshot.value
        if verbose:
            sink.emit(
                "knowledge_records_decoded",
                "debug",
                count=len(state.claims)
                + len(state.relations)
                + len(state.evidence)
                + len(state.decisions)
                + len(state.transformations)
                + len(state.events),
            )
            sink.emit("knowledge_snapshot_validated", "debug", count=len(state.notes))
            refused = sum(
                1
                for item in state.diagnostics
                if item.code
                in {
                    "invalid_knowledge_record",
                    "unsupported_knowledge_schema",
                    "knowledge_limit",
                    "knowledge_conflict",
                    "unsupported_relation_type",
                    "invalid_knowledge_timestamp",
                }
            )
            if refused:
                sink.emit("knowledge_record_refused", "warning", count=refused)
            if not state.complete or any(item.severity in {"warning", "blocking"} for item in state.diagnostics):
                sink.emit("knowledge_snapshot_partial", "warning", count=len(state.diagnostics))
        if command == "lint":
            legacy, extra = _legacy_previews(session, inventory)
            diagnostics = (*state.diagnostics, *extra)
            blocking = any(item.severity == "blocking" for item in diagnostics) or any(
                item.state == "quarantined" for item in state.classifications
            )
            result: dict[str, object] = {
                "diagnostics": _public_diagnostics(diagnostics),
                "legacy": legacy,
                "partial": not state.complete,
            }
            exit_override = 4 if blocking else 0
        elif command == "resolve":
            is_wikilink = args.query.strip().startswith("[[") and args.query.strip().endswith("]]")
            if is_wikilink != (args.origin is not None):
                return _finish_error("knowledge", args, Error("INVALID_ARGUMENT"), str(request_id), sink)
            origin = None
            if args.origin is not None:
                try:
                    origin = NoteId.parse(args.origin.lower())
                except ValueError:
                    return _finish_error("knowledge", args, Error("NOT_FOUND"), str(request_id), sink)
            resolution = resolve_entity(state, args.query, origin)
            result = {
                "state": resolution.state,
                "method": resolution.method,
                "note_id": resolution.note_id.value if resolution.note_id is not None else None,
                "candidates": [item.value for item in resolution.candidates],
                "truncated": resolution.truncated,
            }
            exit_override = 0
        elif command == "candidates":
            endpoint = _parse_endpoint(args.endpoint)
            if endpoint is None:
                return _finish_error("knowledge", args, Error("NOT_FOUND"), str(request_id), sink)
            proposals: tuple[Relation, ...] = ()
            if args.proposal_stdin:
                proposal_raw = _read_stdin(1024 * 1024)
                if isinstance(proposal_raw, Err):
                    return _finish_error("knowledge", args, proposal_raw.error, str(request_id), sink)
                proposal_decoded = _decode_proposal_array(proposal_raw.value)
                if isinstance(proposal_decoded, Err):
                    return _finish_error("knowledge", args, proposal_decoded.error, str(request_id), sink)
                proposals = proposal_decoded.value
            try:
                review = review_candidates(state, endpoint, args.limit, proposals)
            except ValueError:
                return _finish_error("knowledge", args, Error("INVALID_ARGUMENT"), str(request_id), sink)
            result = {
                "items": [
                    {
                        "relation_id": item.relation.id.value,
                        "kind": item.relation.kind,
                        "status": item.relation.status,
                        "source": _endpoint_payload(item.relation.source),
                        "target": _endpoint_payload(item.relation.target),
                        "evidence_ids": [evidence.value for evidence in item.evidence_ids],
                    }
                    for item in review.items
                ],
                "refusals": [{"relation_id": item.relation_id.value, "code": item.code} for item in review.refusals],
                "truncated": review.truncated,
            }
            exit_override = 0
        elif command == "provenance":
            try:
                evidence_id = EvidenceId.parse(args.evidence_id.lower())
            except ValueError:
                return _finish_error("knowledge", args, Error("NOT_FOUND"), str(request_id), sink)
            inspection = inspect_evidence(
                state,
                evidence_id,
                include_excerpt=bool(args.excerpt),
                reader=session,
                parser=compose_parser(),
            )
            result = {
                "state": inspection.state,
                "historical": inspection.historical,
                "evidence_id": None if inspection.evidence is None else inspection.evidence.id.value,
                "check": None
                if inspection.check is None
                else {"state": inspection.check.state, "reason": inspection.check.reason},
                "anchor": None if inspection.evidence is None else _anchor_payload(inspection.evidence.anchor),
                "attribution": None if inspection.evidence is None else inspection.evidence.attribution,
                "confidence": None if inspection.evidence is None else inspection.evidence.confidence,
                "attachments_missing": [path.value for path in inspection.attachments_missing],
                "temporal": None
                if inspection.evidence is None
                else {
                    "observed_at": inspection.evidence.temporal.observed_at,
                    "valid_from": inspection.evidence.temporal.valid_from,
                    "valid_until": inspection.evidence.temporal.valid_until,
                    "software": inspection.evidence.temporal.software,
                    "version": inspection.evidence.temporal.version,
                },
                "excerpt": None
                if inspection.excerpt is None
                else {
                    "state": inspection.excerpt.state,
                    "text": inspection.excerpt.text,
                    "byte_length": inspection.excerpt.byte_length,
                },
            }
            if inspection.evidence is None:
                return _finish_error("knowledge", args, Error("NOT_FOUND"), str(request_id), sink)
            if args.excerpt and (inspection.excerpt is None or inspection.excerpt.state != "ok"):
                return _finish_error("knowledge", args, Error("NOT_FOUND"), str(request_id), sink)
            exit_override = 0
        elif command in {"path", "neighbors"}:
            if command == "path":
                source = _parse_endpoint(args.from_endpoint)
                target = _parse_endpoint(args.to_endpoint)
                if source is None or target is None:
                    return _finish_error("knowledge", args, Error("NOT_FOUND"), str(request_id), sink)
            else:
                source = _parse_endpoint(args.endpoint)
                target = None
                if source is None:
                    return _finish_error("knowledge", args, Error("NOT_FOUND"), str(request_id), sink)
            query = _knowledge_query(args, state)
            if isinstance(query, Err):
                return _finish_error("knowledge", args, query.error, str(request_id), sink)
            graph_started = time.monotonic()
            graph = _graph_for(state)
            if verbose:
                sink.emit(
                    "knowledge_graph_built",
                    "debug",
                    count=len(state.confirmed_relations()),
                    elapsed_ms=int((time.monotonic() - graph_started) * 1000),
                )
            if command == "path":
                assert target is not None
                path_outcome = graph.path(source, target, query.value)
                if isinstance(path_outcome, Err):
                    return _finish_error("knowledge", args, path_outcome.error, str(request_id), sink)
                result = _path_payload(path_outcome.value)
                result["temporal_filter"] = query.value.temporal_filter
                if verbose:
                    sink.emit("knowledge_graph_query", "debug", count=path_outcome.value.scanned_edges)
                    if path_outcome.value.state in {"budget_exhausted", "incomplete_snapshot"}:
                        sink.emit("knowledge_query_incomplete", "warning", count=1)
            else:
                neighbor_outcome = graph.neighbors(source, query.value)
                if isinstance(neighbor_outcome, Err):
                    return _finish_error("knowledge", args, neighbor_outcome.error, str(request_id), sink)
                page = neighbor_outcome.value
                result = {
                    "items": [
                        {
                            "relation_id": item.relation_id.value,
                            "kind": item.kind,
                            "endpoint": _endpoint_payload(item.endpoint),
                            "direction": item.direction,
                            "evidence_ids": [evidence.value for evidence in item.evidence_ids],
                        }
                        for item in page.items
                    ],
                    "truncated": page.truncated,
                    "temporal_filter": query.value.temporal_filter,
                }
                if verbose:
                    sink.emit("knowledge_graph_query", "debug", count=len(page.items))
                    if page.truncated:
                        sink.emit("knowledge_query_incomplete", "warning", count=1)
            exit_override = 0
        elif command == "export":
            records: list[InterchangeRecord] = []
            for metadata_entry in inventory.entries:
                if metadata_entry.kind != "metadata" or not metadata_entry.path.value.endswith(".json"):
                    continue
                if metadata_entry.content_hash is None:
                    read = session.read(metadata_entry.path, MAX_RECORD_BYTES)
                else:
                    read = session.read_verified(metadata_entry.path, metadata_entry.content_hash, MAX_RECORD_BYTES)
                if isinstance(read, Err):
                    return _finish_error("knowledge", args, read.error, str(request_id), sink)
                export_decoded = decode_record(metadata_entry.path, read.value)
                if isinstance(export_decoded, RecordRefusal):
                    return _finish_error("knowledge", args, Error("INVALID_ARGUMENT"), str(request_id), sink)
                records.append(InterchangeRecord(metadata_entry.path, read.value.decode("utf-8")))
            snapshots = tuple(
                InterchangeSnapshot(snapshot_entry.path, snapshot_entry.content_hash)
                for snapshot_entry in inventory.entries
                if snapshot_entry.kind in {"note", "attachment", "original"} and snapshot_entry.content_hash is not None
            )
            note_paths = tuple(note_entry.path for note_entry in inventory.entries if note_entry.kind == "note")
            envelope = encode_interchange(
                Interchange(
                    tuple(sorted(records, key=lambda item: item.path.value)),
                    tuple(sorted(snapshots, key=lambda item: item.path.value)),
                    tuple(sorted(note_paths)),
                )
            )
            if len(envelope.encode("utf-8")) > MAX_INTERCHANGE_BYTES:
                return _finish_error("knowledge", args, Error("INVALID_ARGUMENT"), str(request_id), sink)
            final = load_knowledge_snapshot(
                inventory,
                session,
                compose_parser(),
                session=session,
                rules=rules,
            )
            if isinstance(final, Err):
                return _finish_error("knowledge", args, final.error, str(request_id), sink)
            if verbose:
                sink.emit(
                    "knowledge_command_completed",
                    "debug",
                    count=len(records),
                    elapsed_ms=int((time.monotonic() - started) * 1000),
                )
            print(envelope, end="")
            return 0
        elif command == "check-import":
            import_raw = _read_stdin(MAX_MANIFEST_JSON_BYTES * 2)
            if isinstance(import_raw, Err):
                return _finish_error("knowledge", args, import_raw.error, str(request_id), sink)
            import_decoded = decode_interchange(import_raw.value)
            if isinstance(import_decoded, RecordRefusal):
                return _finish_error("knowledge", args, Error("INVALID_ARGUMENT"), str(request_id), sink)
            import_envelope = import_decoded
            by_path = {entry.path.value: entry for entry in inventory.entries}
            for snapshot_entry in import_envelope.snapshots:
                source_entry = by_path.get(snapshot_entry.path.value)
                if source_entry is None:
                    return _finish_error("knowledge", args, Error("NOT_FOUND"), str(request_id), sink)
                if source_entry.content_hash != snapshot_entry.sha256:
                    return _finish_error("knowledge", args, Error("STALE_REVISION"), str(request_id), sink)
            destination_notes = {entry.path for entry in inventory.entries if entry.kind == "note"}
            if destination_notes != set(import_envelope.note_paths):
                return _finish_error("knowledge", args, Error("INVALID_ARGUMENT"), str(request_id), sink)
            imported = load_knowledge_snapshot(
                inventory,
                session,
                compose_parser(),
                RecordInput(
                    kind="interchange",
                    records=tuple((item.path, item.raw_text) for item in import_envelope.records),
                ),
                session=session,
                rules=rules,
            )
            if isinstance(imported, Err):
                return _finish_error("knowledge", args, imported.error, str(request_id), sink)
            result = {
                "state": "validated",
                "notes": len(imported.value.notes),
                "records": len(import_envelope.records),
                "graph_digest": _graph_digest(imported.value),
                "partial": not imported.value.complete,
            }
            exit_override = 0
        else:
            parser.error(f"unknown knowledge subcommand: {command}")
        checked = session.validate_root()
        if isinstance(checked, Err):
            return _finish_error("knowledge", args, checked.error, str(request_id), sink)
        if verbose:
            sink.emit(
                "knowledge_command_completed",
                "debug",
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )
        if getattr(args, "json", False) or command == "lint":
            payload: dict[str, object] = {
                "schema_version": 1,
                "ok": True,
                "result": result,
                "error": None,
            }
            _print_json(payload)
        else:
            for key, value in result.items():
                print(f"{key}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")
        return exit_override
    finally:
        session.close()


def _run_vault(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.vault_command in {"inspect", "scan"}:
        return _run_vault_inspect(args)
    if args.vault_command == "parse":
        return _run_vault_parse(args)
    if args.vault_command == "structure":
        return _run_vault_structure(args)
    if args.vault_command == "ids":
        return _run_vault_ids(args)
    if args.vault_command == "migrate-ids":
        args.write_drafts = False
        return _run_vault_ids(args)
    parser.error("vault requires a subcommand")


def _run_source(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.source_command in {"import", "ingest"}:
        return _run_source_import(args)
    parser.error("source requires a subcommand")


def _review_state(paths: object, root: Path) -> Result[JsonReviewStateStore]:
    from knot_base.runtime.paths import XdgPaths

    if not isinstance(paths, XdgPaths):
        return err("INTERNAL")
    store = compose_state_store(paths, root)
    if isinstance(store, Err):
        return store
    return ok(JsonReviewStateStore(store.value))


def _review_data_reader(paths: object, root: Path) -> Result[DerivedStoreReader]:
    from knot_base.runtime.paths import XdgPaths

    if not isinstance(paths, XdgPaths):
        return err("INTERNAL")
    return compose_compiler_reader(paths, root)


def _inventory_paths_digest(inventory: object) -> ContentHash:
    from knot_base.domain.compilation import inventory_paths_digest
    from knot_base.domain.vault import VaultInventory

    if not isinstance(inventory, VaultInventory):
        return ContentHash.of_bytes(b"inventory")
    return inventory_paths_digest(tuple(entry.path for entry in inventory.entries))


def _review_baseline(
    inventory: object,
    checkout_binding: CheckoutBinding,
    git_head: str,
) -> ReviewBaseline:
    from knot_base.domain.vault import VaultInventory

    paths = tuple(entry.path for entry in inventory.entries) if isinstance(inventory, VaultInventory) else ()
    return ReviewBaseline(
        base_revision=Revision(
            revision_digest([(path, ContentHash.of_bytes(path.value.encode())) for path in paths], "review-vault")
        ),
        git_head=git_head,
        policy_digest=ContentHash.of_bytes(b"v1-06-review-policy"),
        checkout=checkout_binding,
        inventory_digest=_inventory_paths_digest(inventory),
        retrieval_generation=_inventory_paths_digest(inventory).value,
    )


def _compiler_observed_baseline(
    root: Path,
    paths: XdgPaths,
    settings: Settings,
    *,
    git_head: str,
    checkout: CheckoutBinding,
) -> Result[ReviewBaseline]:
    from knot_base.application.compiler_snapshot import compilation_policy_digest

    session = compose_knowledge_reader(root)
    opened = session.open()
    if isinstance(opened, Err):
        return opened
    try:
        rules = _knowledge_rules(settings)
        scanned = session.scan(rules)
        if isinstance(scanned, Err):
            return scanned
        snapshot = load_knowledge_snapshot(
            scanned.value,
            session,
            compose_parser(),
            session=session,
            rules=rules,
            retrieval=True,
        )
        if isinstance(snapshot, Err):
            return snapshot
        view_result = build_retrieval_snapshot(snapshot.value)
        if isinstance(view_result, Err):
            return view_result
        view = view_result.value
        index_result = compose_retrieval_index(paths, root)
        if isinstance(index_result, Err):
            return index_result
        index = index_result.value
        if not index.exists():
            return err("UNAVAILABLE")
        generation = index.generation()
        if isinstance(generation, Err):
            return generation
        if generation.value != view.generation:
            return err("STALE_REVISION")
        context = view.knowledge.link_context
        inventory = tuple(sorted({path for path, _entry in context.by_path})) if context is not None else ()
        return ok(
            ReviewBaseline(
                base_revision=view.revision,
                git_head=git_head,
                policy_digest=compilation_policy_digest(CompilationLimits()),
                checkout=checkout,
                inventory_digest=inventory_paths_digest(inventory),
                retrieval_generation=view.generation,
            )
        )
    finally:
        session.close()


def _observe_review_baseline(
    root: Path,
    paths: XdgPaths,
    settings: Settings,
    origin: str,
    *,
    git_head: str,
    inventory: object,
    checkout: CheckoutBinding,
) -> Result[ReviewBaseline]:
    from knot_base.domain.vault import VaultInventory, inventory_digest

    if not isinstance(inventory, VaultInventory):
        return err("INTERNAL")
    if origin == "compiler":
        return _compiler_observed_baseline(root, paths, settings, git_head=git_head, checkout=checkout)
    generic = _review_baseline(inventory, checkout, git_head)
    if origin == "identity":
        return ok(replace(generic, inventory_digest=inventory_digest(inventory)))
    return ok(generic)


def _review_readers(root: Path, paths: object, cache: CompilerCache) -> Result[ReviewReaders]:
    from knot_base.runtime.paths import XdgPaths
    from knot_base.runtime.safe_read import open_root, read_regular, read_selected_file

    if not isinstance(paths, XdgPaths):
        return err("INTERNAL")
    data = compose_data_store(paths)
    if isinstance(data, Err):
        return data
    reader = _review_data_reader(paths, root)
    if isinstance(reader, Err):
        return reader

    def read_vault(path: VaultRelativePath, limit: int) -> Result[bytes]:
        try:
            with open_root(root) as root_fd:
                return read_regular(root_fd, path, limit=limit)
        except OSError:
            return err("IO_FAILURE")

    return ok(
        ReviewReaders(
            cache=cache,
            identity_reader=reader.value,
            _store=data.value,
            read_vault=read_vault,
            read_selected=lambda path, limit: read_selected_file(path, limit=limit),
        )
    )


def _note_ids(root: Path, inventory: object) -> tuple[tuple[VaultRelativePath, NoteId], ...]:
    from knot_base.domain.vault import VaultInventory

    if not isinstance(inventory, VaultInventory):
        return ()
    parsed = _read_frontmatter(root, inventory)
    found: list[tuple[VaultRelativePath, NoteId]] = []
    for path, frontmatter in parsed:
        if frontmatter is None or frontmatter.id_value is None:
            continue
        try:
            found.append((path, NoteId.parse(frontmatter.id_value)))
        except ValueError:
            continue
    return tuple(found)


def _live_session_for(
    root: Path,
    paths: object,
    change: object,
    *,
    inventory: object,
    baseline: ReviewBaseline,
    cache: CompilerCache,
) -> Result[LiveVaultSession]:
    from knot_base.domain.reviewed_changes import ReviewedChangeSet
    from knot_base.runtime.safe_read import open_root, read_regular

    if not isinstance(change, ReviewedChangeSet):
        return err("INTERNAL")

    def read_vault(path: VaultRelativePath, limit: int) -> Result[bytes]:
        try:
            with open_root(root) as root_fd:
                return read_regular(root_fd, path, limit=limit)
        except OSError:
            return err("IO_FAILURE")

    def read_blob(ref: BlobRef) -> Result[bytes]:
        key = str(ref.key)
        if key.startswith("compiler/blob/"):
            return cache.read_blob(ref)
        reader = _review_data_reader(paths, root)
        if isinstance(reader, Err):
            return reader
        payload = reader.value.read_bytes(CacheKey(key), ref.size + 1)
        if isinstance(payload, Err):
            return payload
        if payload.value is None:
            return err("NOT_FOUND")
        if ContentHash.of_bytes(payload.value) != ref.content_hash:
            return err("IO_FAILURE")
        return ok(payload.value)

    def status(path: VaultRelativePath) -> Result[Existence]:
        try:
            descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError:
            return err("UNSAFE_PATH")
        try:
            for part in path.parts[:-1]:
                try:
                    next_descriptor = os.open(
                        part,
                        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                        dir_fd=descriptor,
                    )
                except FileNotFoundError:
                    return ok("missing")
                except OSError:
                    return ok("unsafe")
                os.close(descriptor)
                descriptor = next_descriptor
            try:
                os.stat(path.parts[-1], dir_fd=descriptor, follow_symlinks=False)
            except FileNotFoundError:
                return ok("missing")
            except OSError:
                return ok("unsafe")
            return ok("file")
        finally:
            os.close(descriptor)

    return ok(
        LiveVaultSession(
            checkout=baseline.checkout,
            git_head=baseline.git_head,
            base_revision=baseline.base_revision,
            policy_digest=baseline.policy_digest,
            inventory_digest=baseline.inventory_digest,
            retrieval_generation=baseline.retrieval_generation,
            read=read_vault,
            read_blob=read_blob,
            note_ids=_note_ids(root, inventory),
            status=status,
            paths=tuple(entry.path for entry in inventory.entries) if isinstance(inventory, VaultInventory) else (),
        )
    )


def _review_command_unavailable(command: str, args: argparse.Namespace, code: str = "UNAVAILABLE") -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    configure_logging(sys.stderr, verbose=bool(getattr(args, "verbose", False)))
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    return _finish_error(command, args, Error(code), str(request_id), sink)


@dataclass(frozen=True, slots=True)
class _ReviewRuntime:
    root: Path
    paths: XdgPaths
    settings: Settings
    request_id: str


def _review_runtime(args: argparse.Namespace, command: str) -> _ReviewRuntime | int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    configure_logging(sys.stderr, verbose=bool(getattr(args, "verbose", False)))
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error(command, args, resolved.error, str(request_id), sink)
    root, paths, settings = resolved.value
    return _ReviewRuntime(root, paths, settings, str(request_id))


def _review_error(command: str, args: argparse.Namespace, error: Error) -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    configure_logging(sys.stderr, verbose=bool(getattr(args, "verbose", False)))
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    return _finish_error(command, args, error, str(request_id), sink)


def _review_success(command: str, args: argparse.Namespace, result: dict[str, object], text: list[str]) -> int:
    if getattr(args, "json", False):
        _print_json({"schema_version": 1, "ok": True, "command": command, "result": result, "error": None})
    else:
        for line in text:
            print(line)
    return 0


def _load_review_bundle(
    store: JsonReviewStateStore,
    proposal_id: ProposalId,
    revision: int,
) -> Result[tuple[ReviewedChangeSet, ReviewProjection, ReviewRecord]]:
    change_payload = store.read_revision(proposal_id, revision)
    if isinstance(change_payload, Err):
        return change_payload
    if change_payload.value is None:
        return err("NOT_FOUND")
    try:
        change = decode_review_changeset(json.dumps(change_payload.value).encode("utf-8"))
    except ValueError:
        return err("IO_FAILURE")
    projection_payload = store.read_projection(proposal_id, revision)
    if isinstance(projection_payload, Err):
        return projection_payload
    if projection_payload.value is None:
        return err("NOT_FOUND")
    projection = projection_from_payload(projection_payload.value)
    if isinstance(projection, Err):
        return projection
    record = load_record(store, proposal_id)
    if isinstance(record, Err):
        return record
    if record.value is None:
        return err("NOT_FOUND")
    return ok((change, projection.value, record.value))


def _run_proposals_stage(args: argparse.Namespace) -> int:
    command = "proposals_stage"
    runtime = _review_runtime(args, command)
    if isinstance(runtime, int):
        return runtime
    root, paths, settings = runtime.root, runtime.paths, runtime.settings
    inventory = _inventory(root, settings)
    if isinstance(inventory, Err):
        return _review_error(command, args, inventory.error)
    probe = compose_git_probe().probe(root)
    git_head = probe.value.head if isinstance(probe, Ok) and probe.value.head else "0" * 40
    identity = identify_vault(root)
    if isinstance(identity, Err):
        return _review_error(command, args, identity.error)
    from knot_base.domain.changes import CheckoutBinding

    checkout_binding = CheckoutBinding(identity.value.fingerprint, identity.value.device, identity.value.inode)
    cache_result = compose_compiler_cache(paths, root)
    if isinstance(cache_result, Err):
        return _review_error(command, args, cache_result.error)
    cache_store, derived_reader = cache_result.value
    writer_cache = CompilerCache(cache_store, derived_reader)
    reader_result = compose_compiler_reader(paths, root)
    if isinstance(reader_result, Err):
        return _review_error(command, args, reader_result.error)
    readers_result = _review_readers(root, paths, writer_cache)
    if isinstance(readers_result, Err):
        return _review_error(command, args, readers_result.error)
    if args.origin == "compiler":
        if args.proposal is None or args.draft_set is not None or args.manifest is not None:
            return _review_error(command, args, Error("INVALID_ARGUMENT"))
    elif args.origin == "identity":
        if args.draft_set is None or args.proposal is not None or args.version is not None or args.manifest is not None:
            return _review_error(command, args, Error("INVALID_ARGUMENT"))
    elif args.origin == "operator" and (
        args.manifest is None or args.proposal is not None or args.version is not None or args.draft_set is not None
    ):
        return _review_error(command, args, Error("INVALID_ARGUMENT"))
    observed = _observe_review_baseline(
        root,
        paths,
        settings,
        args.origin,
        git_head=git_head,
        inventory=inventory.value,
        checkout=checkout_binding,
    )
    if isinstance(observed, Err):
        return _review_error(command, args, observed.error)
    selectors = ReviewSelectors(
        origin=args.origin,
        proposal_id=ProposalId(args.proposal) if args.proposal else None,
        version=args.version,
        draft_set_digest=args.draft_set,
        manifest_bytes=args.manifest.read_bytes() if args.manifest is not None else None,
    )
    loaded = load_review_origin(selectors, readers_result.value, observed.value)
    if isinstance(loaded, Err):
        return _review_error(command, args, loaded.error)
    change = loaded.value.change
    session = _live_session_for(
        root,
        paths,
        change,
        inventory=inventory.value,
        baseline=observed.value,
        cache=writer_cache,
    )
    if isinstance(session, Err):
        return _review_error(command, args, session.error)
    validated = validate_proposal(change, session.value)
    if isinstance(validated, Err):
        return _review_error(command, args, validated.error)
    projection = project_review(validated.value)
    if isinstance(projection, Err):
        return _review_error(command, args, projection.error)
    state = _review_state(paths, root)
    if isinstance(state, Err):
        return _review_error(command, args, state.error)
    record = new_record(change)
    validated_record = mark_validated(change, record)
    if isinstance(validated_record, Err):
        return _review_error(command, args, validated_record.error)
    existing = load_record(state.value, change.proposal_id)
    if isinstance(existing, Err):
        return _review_error(command, args, existing.error)
    if existing.value is None or existing.value.review_digest != review_digest(change):
        persisted = persist_transition(
            state.value,
            validated_record.value,
            expected_sequence=existing.value.sequence if existing.value is not None else None,
        )
        if isinstance(persisted, Err):
            return _review_error(command, args, persisted.error)
    written_change = state.value.write_revision(change.proposal_id, change.revision_number, review_payload(change))
    if isinstance(written_change, Err):
        return _review_error(command, args, written_change.error)
    written_projection = state.value.write_projection(
        change.proposal_id,
        change.revision_number,
        projection_payload(projection.value),
    )
    if isinstance(written_projection, Err):
        return _review_error(command, args, written_projection.error)
    result = {
        "proposal_id": str(change.proposal_id),
        "version": change.revision_number,
        "digest": review_digest(change).value,
        "scope": list(review_scope(change)),
        "acknowledgements": list(projection.value.acknowledgements),
        "coverage": list(projection.value.checks),
        "warnings": len(projection.value.risks),
    }
    return _review_success(
        command,
        args,
        result,
        [
            f"proposal: {change.proposal_id}",
            f"version: {change.revision_number}",
            f"digest: {review_digest(change).value}",
            f"paths: {len(review_scope(change))}",
            f"acknowledgements: {len(projection.value.acknowledgements)}",
        ],
    )


def _filter_diff_section(text: str, ordinal: int) -> str:
    marker = f"=== {ordinal}: "
    start = text.find(marker)
    if start < 0:
        return ""
    following = text.find("\n=== ", start + 1)
    return text[start:] if following < 0 else text[start : following + 1]


def _run_proposals_show(args: argparse.Namespace, *, diff_only: bool = False) -> int:
    command = "proposals_diff" if diff_only else "proposals_show"
    if getattr(args, "cursor", None) is not None:
        return _review_error(command, args, Error("INVALID_ARGUMENT"))
    runtime = _review_runtime(args, command)
    if isinstance(runtime, int):
        return runtime
    root, paths, _settings = runtime.root, runtime.paths, runtime.settings
    state = _review_state(paths, root)
    if isinstance(state, Err):
        return _review_error(command, args, state.error)
    bundle = _load_review_bundle(state.value, ProposalId(args.proposal), args.version)
    if isinstance(bundle, Err):
        return _review_error(command, args, bundle.error)
    change, projection, _record = bundle.value
    operation_selector = getattr(args, "operation", None)
    selected_ordinal: int | None = None
    if operation_selector is not None:
        matched = [
            operation
            for operation in change.operations
            if str(operation.ordinal) == operation_selector
            or (operation.op_id is not None and operation.op_id.value == operation_selector)
        ]
        if not matched:
            return _review_error(command, args, Error("NOT_FOUND"))
        selected_ordinal = matched[0].ordinal
    if diff_only:
        text = projection.diff if selected_ordinal is None else _filter_diff_section(projection.diff, selected_ordinal)
        if selected_ordinal is not None and not text:
            return _review_error(command, args, Error("NOT_FOUND"))
        if getattr(args, "json", False):
            return _review_success(command, args, {"diff": text}, [])
        print(text)
        return 0
    section = getattr(args, "section", None)
    payload = projection_payload(projection)
    if selected_ordinal is not None:
        raw_operations = payload.get("operations")
        if isinstance(raw_operations, list):
            payload = {
                **payload,
                "operations": [
                    item
                    for item in raw_operations
                    if isinstance(item, dict) and item.get("ordinal") == selected_ordinal
                ],
            }
    if section == "structure":
        payload = {
            "proposal_id": projection.proposal_id,
            "revision_number": projection.revision_number,
            "review_digest": projection.review_digest.value,
            "operations": payload["operations"],
            "new_notes": payload["new_notes"],
            "changed_notes": payload["changed_notes"],
        }
    elif section == "coverage":
        payload = {"review_digest": projection.review_digest.value, "checks": payload["checks"]}
    elif section == "assets":
        payload = {"assets": payload["assets"]}
    elif section == "links":
        payload = {"scope": payload["scope"]}
    elif section == "audit":
        history = state.value.history(change.proposal_id)
        payload = {"audit": list(history.value) if isinstance(history, Ok) else []}
    if getattr(args, "json", False):
        return _review_success(command, args, payload, [])
    if section is not None:
        print(f"section: {section}")
        for key, value in payload.items():
            print(f"{key}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")
        return 0
    print(f"proposal: {projection.proposal_id}")
    print(f"version: {projection.revision_number}")
    print(f"digest: {projection.review_digest.value}")
    for operation in projection.operations:
        if selected_ordinal is not None and operation.ordinal != selected_ordinal:
            continue
        print(f"operation: {operation.ordinal} {operation.kind} {operation.target} {operation.note_id or ''}")
    for risk in projection.risks:
        print(f"risk: {risk}")
    return 0


def _run_proposals_approve(args: argparse.Namespace) -> int:
    command = "proposals_approve"
    runtime = _review_runtime(args, command)
    if isinstance(runtime, int):
        return runtime
    root, paths, _settings = runtime.root, runtime.paths, runtime.settings
    state = _review_state(paths, root)
    if isinstance(state, Err):
        return _review_error(command, args, state.error)
    bundle = _load_review_bundle(state.value, ProposalId(args.proposal), args.version)
    if isinstance(bundle, Err):
        return _review_error(command, args, bundle.error)
    change, projection, record = bundle.value
    if review_digest(change).value != args.digest:
        return _review_error(command, args, Error("APPROVAL_INVALID"))
    gateway = TerminalReviewGateway()
    confirmation = gateway.confirm(projection)
    if isinstance(confirmation, Err):
        return _review_error(command, args, confirmation.error)
    approved = record_approval(
        record,
        projection,
        acknowledged=confirmation.value.acknowledgements,
        reviewer=confirmation.value.reviewer,
        challenge=confirmation.value.challenge,
    )
    if isinstance(approved, Err):
        return _review_error(command, args, approved.error)
    persisted = persist_transition(state.value, approved.value, expected_sequence=record.sequence)
    if isinstance(persisted, Err):
        return _review_error(command, args, persisted.error)
    result = {"proposal_id": args.proposal, "version": args.version, "state": "APPROVED"}
    return _review_success(command, args, result, [f"approved: {args.proposal}@{args.version}"])


def _run_proposals_reject(args: argparse.Namespace) -> int:
    command = "proposals_reject"
    runtime = _review_runtime(args, command)
    if isinstance(runtime, int):
        return runtime
    root, paths, _settings = runtime.root, runtime.paths, runtime.settings
    state = _review_state(paths, root)
    if isinstance(state, Err):
        return _review_error(command, args, state.error)
    bundle = _load_review_bundle(state.value, ProposalId(args.proposal), args.version)
    if isinstance(bundle, Err):
        return _review_error(command, args, bundle.error)
    change, _projection, record = bundle.value
    if review_digest(change).value != args.digest:
        return _review_error(command, args, Error("APPROVAL_INVALID"))
    if args.exclude:
        subset = select_subset(change, frozenset(args.exclude))
        if isinstance(subset, Err):
            return _review_error(command, args, subset.error)
        inventory = _inventory(root, _settings)
        if isinstance(inventory, Err):
            return _review_error(command, args, inventory.error)
        probe = compose_git_probe().probe(root)
        git_head = probe.value.head if isinstance(probe, Ok) and probe.value.head else "0" * 40
        identity = identify_vault(root)
        if isinstance(identity, Err):
            return _review_error(command, args, identity.error)
        from knot_base.domain.changes import CheckoutBinding

        checkout_binding = CheckoutBinding(identity.value.fingerprint, identity.value.device, identity.value.inode)
        reader_result = compose_compiler_reader(paths, root)
        if isinstance(reader_result, Err):
            return _review_error(command, args, reader_result.error)
        cache = CompilerCache(None, reader_result.value)
        observed = _observe_review_baseline(
            root,
            paths,
            _settings,
            subset.value.origin_kind,
            git_head=git_head,
            inventory=inventory.value,
            checkout=checkout_binding,
        )
        if isinstance(observed, Err):
            return _review_error(command, args, observed.error)
        session = _live_session_for(
            root,
            paths,
            subset.value,
            inventory=inventory.value,
            baseline=observed.value,
            cache=cache,
        )
        if isinstance(session, Err):
            return _review_error(command, args, session.error)
        validated = validate_proposal(subset.value, session.value)
        if isinstance(validated, Err):
            return _review_error(command, args, validated.error)
        projection = project_review(validated.value)
        if isinstance(projection, Err):
            return _review_error(command, args, projection.error)
        child = mark_validated(subset.value, new_record(subset.value))
        if isinstance(child, Err):
            return _review_error(command, args, child.error)
        persisted = persist_transition(state.value, child.value, expected_sequence=record.sequence)
        if isinstance(persisted, Err):
            return _review_error(command, args, persisted.error)
        state.value.write_revision(subset.value.proposal_id, subset.value.revision_number, review_payload(subset.value))
        state.value.write_projection(
            subset.value.proposal_id,
            subset.value.revision_number,
            projection_payload(projection.value),
        )
        return _review_success(
            command,
            args,
            {
                "proposal_id": str(subset.value.proposal_id),
                "version": subset.value.revision_number,
                "digest": review_digest(subset.value).value,
            },
            [f"selected subset: {subset.value.proposal_id}@{subset.value.revision_number}"],
        )
    rejected = record_rejection(record, args.reason or "rejected by operator")
    if isinstance(rejected, Err):
        return _review_error(command, args, rejected.error)
    persisted = persist_transition(state.value, rejected.value, expected_sequence=record.sequence)
    if isinstance(persisted, Err):
        return _review_error(command, args, persisted.error)
    return _review_success(
        command,
        args,
        {"proposal_id": args.proposal, "version": args.version, "state": "REJECTED"},
        [f"rejected: {args.proposal}@{args.version}"],
    )


def _run_proposals_apply(args: argparse.Namespace) -> int:
    command = "proposals_apply"
    runtime = _review_runtime(args, command)
    if isinstance(runtime, int):
        return runtime
    root, paths, settings = runtime.root, runtime.paths, runtime.settings
    state = _review_state(paths, root)
    if isinstance(state, Err):
        return _review_error(command, args, state.error)
    bundle = _load_review_bundle(state.value, ProposalId(args.proposal), args.version)
    if isinstance(bundle, Err):
        return _review_error(command, args, bundle.error)
    change, projection, record = bundle.value
    if review_digest(change).value != args.digest:
        return _review_error(command, args, Error("APPROVAL_INVALID"))
    if record.state != "APPROVED":
        return _review_error(command, args, Error("APPROVAL_REQUIRED"))
    gateway = TerminalReviewGateway()
    confirmation = gateway.confirm(projection, mode="apply")
    if isinstance(confirmation, Err):
        return _review_error(command, args, confirmation.error)
    request = build_apply_request(
        change,
        projection,
        record,
        challenge=confirmation.value.challenge,
        acknowledged=confirmation.value.acknowledgements,
    )
    if isinstance(request, Err):
        return _review_error(command, args, request.error)
    from knot_base.domain.changes import issue_permit

    claimed = {"used": False}

    def claim() -> Result[None]:
        if claimed["used"]:
            return err("APPROVAL_INVALID")
        claimed["used"] = True
        return ok(None)

    permit = issue_permit(request.value, claim)
    from knot_base.runtime.git_state import probe_apply_git
    from knot_base.runtime.vault_coordination import check_pending, open_vault_lease

    try:
        with open_vault_lease(root, mode="exclusive") as lease:
            pending = check_pending(lease.descriptor)
            if isinstance(pending, Err):
                return _review_error(command, args, pending.error)
            if pending.value:
                return _review_error(command, args, Error("RECOVERY_REQUIRED"))
            observation = probe_apply_git(root, lease.descriptor)
            if isinstance(observation, Err):
                return _review_error(command, args, observation.error)
            scope_values = (*review_scope(change), *(asset.path.value for asset in change.assets))
            scope_paths = tuple(VaultRelativePath(item) for item in scope_values)
            if observation.value.intersects(scope_paths):
                return _review_error(command, args, Error("GIT_CONFLICT"))
            inventory = _inventory(root, settings)
            if isinstance(inventory, Err):
                return _review_error(command, args, inventory.error)
            identity = identify_vault(root)
            if isinstance(identity, Err):
                return _review_error(command, args, identity.error)
            from knot_base.domain.changes import CheckoutBinding

            checkout_binding = CheckoutBinding(identity.value.fingerprint, identity.value.device, identity.value.inode)
            cache_result = compose_compiler_cache(paths, root)
            if isinstance(cache_result, Err):
                return _review_error(command, args, cache_result.error)
            cache_store_apply, derived_reader_apply = cache_result.value
            cache = CompilerCache(cache_store_apply, derived_reader_apply)
            observed = _observe_review_baseline(
                root,
                paths,
                settings,
                change.origin_kind,
                git_head=observation.value.head,
                inventory=inventory.value,
                checkout=checkout_binding,
            )
            if isinstance(observed, Err):
                return _review_error(command, args, observed.error)
            session = _live_session_for(
                root,
                paths,
                change,
                inventory=inventory.value,
                baseline=observed.value,
                cache=cache,
            )
            if isinstance(session, Err):
                return _review_error(command, args, session.error)
            revalidated = validate_proposal(change, session.value)
            if isinstance(revalidated, Err):
                return _review_error(command, args, revalidated.error)
            applying_record = transition(record, "APPLYING")
            if isinstance(applying_record, Err):
                return _review_error(command, args, applying_record.error)
            applying = persist_transition(
                state.value,
                applying_record.value,
                expected_sequence=record.sequence,
            )
            if isinstance(applying, Err):
                return _review_error(command, args, applying.error)
            journal = ApplyJournal(state.value._store, root)
            transaction_id = ContentHash.of_bytes(
                f"{change.proposal_id}:{change.revision_number}:{review_digest(change).value}:{confirmation.value.challenge}".encode()
            ).value[:32]
            applier = VaultChangeApplier(
                journal,
                root,
                state_root_id=ContentHash.of_bytes(str(paths.state).encode()).value,
                read_blob=session.value.read_blob,
                transaction_id=lambda: transaction_id,
            )
            applied = applier.apply_reviewed(change, permit)
            if isinstance(applied, Err):
                failed_record = transition(applying_record.value, "FAILED")
                if isinstance(failed_record, Ok):
                    persist_transition(
                        state.value,
                        failed_record.value,
                        expected_sequence=applying_record.value.sequence,
                    )
                return _review_error(command, args, applied.error)
            applied_record = persist_transition(
                state.value,
                (lambda value: value)(transition(applying_record.value, "APPLIED").value),  # type: ignore[union-attr]
                expected_sequence=applying_record.value.sequence,
            )
            if isinstance(applied_record, Err):
                return _review_error(command, args, applied_record.error)
            result = {
                "proposal_id": str(change.proposal_id),
                "version": change.revision_number,
                "status": applied.value.status,
                "resulting_revision": applied.value.resulting_revision,
                "transaction_id": transaction_id,
            }
            return _review_success(
                command,
                args,
                result,
                [f"applied: {change.proposal_id}@{change.revision_number}", f"transaction: {transaction_id}"],
            )
    except OSError:
        return _review_error(command, args, Error("BUSY"))


def _run_recover(args: argparse.Namespace) -> int:
    command = "recover"
    runtime = _review_runtime(args, command)
    if isinstance(runtime, int):
        return runtime
    root, paths, _settings = runtime.root, runtime.paths, runtime.settings
    state = _review_state(paths, root)
    if isinstance(state, Err):
        return _review_error(command, args, state.error)
    journal = ApplyJournal(state.value._store, root)
    applier = VaultChangeApplier(
        journal,
        root,
        state_root_id=ContentHash.of_bytes(str(paths.state).encode()).value,
        read_blob=lambda _ref: err("UNAVAILABLE"),
    )
    action = "status" if args.status else "rollback" if args.rollback else "finalize"
    if action != "status":
        confirmation = _terminal_phrase(f"type {action} to continue: ")
        if confirmation != action:
            return _review_error(command, args, Error("APPROVAL_REQUIRED"))
    recovered = applier.recover(args.transaction, action)
    if isinstance(recovered, Err):
        return _review_error(command, args, recovered.error)
    result = {
        "transaction_id": recovered.value.transaction_id,
        "state": recovered.value.state,
        "committed": recovered.value.committed,
        "durability_uncertain": recovered.value.durability_uncertain,
    }
    return _review_success(command, args, result, [f"state: {recovered.value.state}"])


def _terminal_phrase(prompt: str) -> str:
    try:
        import os as _os

        descriptor = _os.open("/dev/tty", _os.O_RDONLY | _os.O_CLOEXEC)
    except OSError:
        return ""
    try:
        _os.write(2, prompt.encode("utf-8"))
        chunks = bytearray()
        while len(chunks) < 1024:
            chunk = _os.read(descriptor, 1)
            if not chunk or chunk in {b"\n", b"\r"}:
                break
            chunks.extend(chunk)
        return bytes(chunks).decode("utf-8", errors="replace").strip()
    except OSError:
        return ""
    finally:
        _os.close(descriptor)


_PROPOSAL_CURSOR_VERSION = 1


def _head_revision(item: dict[str, object]) -> int:
    value = item.get("revision_number")
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _proposal_worklist_digest(items: list[dict[str, object]]) -> str:
    payload = [[str(item.get("proposal_id")), _head_revision(item), str(item.get("review_digest"))] for item in items]
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return hashlib.sha256(b"knot-base:proposal-worklist:v1\x00" + encoded).hexdigest()


def _encode_proposal_cursor(offset: int, digest: str) -> str:
    raw = json.dumps(
        {"v": _PROPOSAL_CURSOR_VERSION, "o": offset, "d": digest},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_proposal_cursor(value: str) -> tuple[int, str] | None:
    try:
        padded = value + "=" * (-len(value) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, UnicodeEncodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or set(payload) != {"v", "o", "d"}:
        return None
    if payload["v"] != _PROPOSAL_CURSOR_VERSION:
        return None
    offset = payload["o"]
    digest = payload["d"]
    if type(offset) is not int or offset < 0 or not isinstance(digest, str):
        return None
    return offset, digest


def _run_proposals_list(args: argparse.Namespace) -> int:
    command = "proposals_list"
    runtime = _review_runtime(args, command)
    if isinstance(runtime, int):
        return runtime
    state = _review_state(runtime.paths, runtime.root)
    if isinstance(state, Err):
        return _review_error(command, args, state.error)
    heads = state.value.list_heads()
    if isinstance(heads, Err):
        return _review_error(command, args, heads.error)
    proposals = sorted(
        heads.value,
        key=lambda item: (str(item.get("proposal_id", "")), _head_revision(item)),
    )
    digest = _proposal_worklist_digest(proposals)
    offset = 0
    restart = False
    if args.cursor is not None:
        decoded = _decode_proposal_cursor(args.cursor)
        if decoded is None:
            return _review_error(command, args, Error("INVALID_ARGUMENT"))
        requested_offset, requested_digest = decoded
        if requested_digest != digest:
            restart = True
        else:
            offset = min(requested_offset, len(proposals))
    limit = max(1, min(args.limit, 200))
    page = proposals[offset : offset + limit]
    next_offset = offset + len(page)
    next_cursor = _encode_proposal_cursor(next_offset, digest) if next_offset < len(proposals) else None
    result: dict[str, object] = {
        "proposals": page,
        "worklist_digest": digest,
        "next_cursor": next_cursor,
        "restart": restart,
    }
    if args.json:
        _review_success(command, args, result, [])
    elif not page:
        print("proposals: none")
    else:
        for item in page:
            proposal = item.get("proposal_id")
            version = item.get("revision_number")
            print(f"{proposal}@{version} {item.get('state')} {item.get('review_digest')}")
        if restart:
            print("cursor: worklist changed; restarted from the first page")
    return 0


def _run_proposals(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.proposals_command is None:
        parser.error("proposals requires a subcommand")
    if args.proposals_command == "stage":
        return _run_proposals_stage(args)
    if args.proposals_command == "list":
        return _run_proposals_list(args)
    if args.proposals_command == "show":
        return _run_proposals_show(args)
    if args.proposals_command == "diff":
        return _run_proposals_show(args, diff_only=True)
    if args.proposals_command == "approve":
        return _run_proposals_approve(args)
    if args.proposals_command == "reject":
        return _run_proposals_reject(args)
    if args.proposals_command == "apply":
        return _run_proposals_apply(args)
    parser.error("unknown proposals subcommand")


_UUID_DIAGNOSTICS = frozenset({"duplicate_note_id", "missing_note_id", "non_uuid_note_id", "malformed_note_id"})
_REFERENCE_DIAGNOSTICS = frozenset(
    {
        "unresolved_heading_anchor",
        "unresolved_block_anchor",
        "ambiguous_link",
        "missing_link_target",
        "case_mismatch_link",
        "unsafe_link_target",
        "missing_attachment",
        "duplicate_basename",
        "unclosed_wikilink",
        "empty_link_target",
        "malformed_embed",
        "case_collision",
        "duplicate_path",
    }
)


def _sync_issue_counts(root: Path, settings: object) -> tuple[int | None, int | None, bool]:
    from knot_base.runtime.settings import Settings

    if not isinstance(settings, Settings):
        return None, None, False
    session = compose_knowledge_reader(root)
    opened = session.open()
    if isinstance(opened, Err):
        return None, None, False
    try:
        rules = _knowledge_rules(settings)
        scanned = session.scan(rules)
        if isinstance(scanned, Err):
            return None, None, False
        snapshot = load_knowledge_snapshot(scanned.value, session, compose_parser(), session=session, rules=rules)
        if isinstance(snapshot, Err):
            return None, None, False
        diagnostics = snapshot.value.diagnostics
        uuid_issues = sum(1 for item in diagnostics if item.code in _UUID_DIAGNOSTICS)
        reference_issues = sum(1 for item in diagnostics if item.code in _REFERENCE_DIAGNOSTICS)
        return uuid_issues, reference_issues, snapshot.value.complete
    finally:
        session.close()


def _run_sync(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.sync_command is None:
        parser.error("sync requires a subcommand")
    command = "sync_verify"
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    configure_logging(sys.stderr, verbose=bool(args.verbose))
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error(command, args, resolved.error, str(request_id), sink)
    root, paths, settings = resolved.value
    from knot_base.runtime.git_state import observe_sync

    observed = observe_sync(root)
    if isinstance(observed, Err):
        return _finish_error(command, args, observed.error, str(request_id), sink)
    status, code = _doctor_index_probe(root, paths, settings)
    index_state = (
        "ok"
        if status == "ok"
        else "missing"
        if code == "INDEX_MISSING"
        else "stale"
        if code == "INDEX_STALE"
        else (code or "unknown").lower()
    )
    pending = 0
    state = _review_state(paths, root)
    if isinstance(state, Ok):
        heads = state.value.list_heads()
        if isinstance(heads, Ok):
            pending = sum(1 for item in heads.value if str(item.get("state")) not in {"APPLIED", "REJECTED"})
    recovery = (root / ".kb-txn").exists()
    uuid_issues, reference_issues, issues_complete = _sync_issue_counts(root, settings)
    verification = build_verification(
        observed.value,
        index_state=index_state,
        pending_proposals=pending,
        recovery_required=recovery,
        uuid_issue_count=uuid_issues,
        reference_issue_count=reference_issues,
        issues_complete=issues_complete,
    )
    payload = {
        "schema_version": 1,
        "ok": verification.ok,
        "command": command,
        "result": verification.payload(),
        "error": None,
    }
    if args.json:
        _print_json(payload)
    else:
        print(f"relation: {verification.relation}")
        print(f"ahead: {verification.ahead}")
        print(f"behind: {verification.behind}")
        print(f"clean: {verification.clean}")
        print(f"index: {verification.index_state}")
        print(f"pending_proposals: {verification.pending_proposals}")
        print(f"recovery_required: {verification.recovery_required}")
        print(f"uuid_issues: {verification.uuid_issue_count}")
        print(f"reference_issues: {verification.reference_issue_count}")
        print("OK" if verification.ok else "NOT ALIGNED")
    return 0 if verification.ok else 1


def _cache_view(root: Path, settings: Settings) -> Result[RetrievalSnapshot]:
    session = compose_knowledge_reader(root)
    opened = session.open()
    if isinstance(opened, Err):
        return opened
    try:
        rules = _knowledge_rules(settings)
        scanned = session.scan(rules)
        if isinstance(scanned, Err):
            return scanned
        snapshot = load_knowledge_snapshot(
            scanned.value, session, compose_parser(), session=session, rules=rules, retrieval=True
        )
        if isinstance(snapshot, Err):
            return snapshot
        view = build_retrieval_snapshot(snapshot.value)
        if isinstance(view, Err):
            return view
        checked = session.validate_root()
        if isinstance(checked, Err):
            return checked
        return view
    finally:
        session.close()


def _run_cache(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.cache_command is None:
        parser.error("cache requires a subcommand")
    command = f"cache_{args.cache_command}"
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if args.cache_command == "status":
        discovered = discover(os.environ, Path.home())
        if isinstance(discovered, Err):
            return _finish_error(command, args, discovered.error, str(request_id), sink)
        loaded = load_settings(discovered.value, args.vault)
        if isinstance(loaded, Err):
            return _finish_error(command, args, loaded.error, str(request_id), sink)
        settings = loaded.value
        if settings.cache_checkout is None:
            return _review_success(
                command,
                args,
                {"state": "disabled", "objects": 0, "complete": True, "artifact": None},
                ["cache: disabled"],
            )
        root = settings.vault_root
        if root is None:
            return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
        store = GitCheckoutCacheStore(settings.cache_checkout, root, discovered.value)
        validated = store.validate()
        if isinstance(validated, Err):
            return _finish_error(command, args, validated.error, str(request_id), sink)
        status = store.status()
        if isinstance(status, Err):
            return _finish_error(command, args, status.error, str(request_id), sink)
        return _review_success(command, args, dict(status.value), [f"cache: {status.value['state']}"])
    resolved = _resolve_root(args)
    if isinstance(resolved, Err):
        return _finish_error(command, args, resolved.error, str(request_id), sink)
    root, paths, settings = resolved.value
    if settings.cache_checkout is None or settings.cache_scope_id is None:
        return _finish_error(command, args, Error("UNAVAILABLE"), str(request_id), sink)
    if args.cache_command == "gc" and not args.dry_run:
        return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
    view = _cache_view(root, settings)
    if isinstance(view, Err):
        return _finish_error(command, args, view.error, str(request_id), sink)
    store = GitCheckoutCacheStore(settings.cache_checkout, root, paths)
    validated = store.validate()
    if isinstance(validated, Err):
        return _finish_error(command, args, validated.error, str(request_id), sink)
    if args.cache_command == "populate":
        try:
            note_id = NoteId.parse(args.note.lower())
        except (ValueError, AttributeError):
            return _finish_error(command, args, Error("INVALID_ARGUMENT"), str(request_id), sink)
        stored = populate_protected_stats(
            store,
            view.value,
            note_id,
            scope_id=settings.cache_scope_id,
            include_obsidian=settings.include_obsidian,
        )
        if isinstance(stored, Err):
            return _finish_error(command, args, stored.error, str(request_id), sink)
        return _review_success(
            command,
            args,
            {"key": stored.value[0], "payload_sha256": stored.value[1]},
            [f"cache key: {stored.value[0]}"],
        )
    report = store.gc_dry_run(
        referenced_keys(
            view.value,
            scope_id=settings.cache_scope_id,
            include_obsidian=settings.include_obsidian,
        )
    )
    if isinstance(report, Err):
        return _finish_error(command, args, report.error, str(request_id), sink)
    return _review_success(command, args, dict(report.value), ["cache gc: dry run only"])


def _eval_error(code: str) -> int:
    print(f"ERROR [{code}] evaluation request failed", file=sys.stderr)
    return 1


def _comparison_markdown(payload: dict[str, object]) -> str:
    lines = [
        "# Knot Base evaluation comparison",
        "",
        f"- Base: `{payload.get('base_run')}`",
        f"- Candidate: `{payload.get('candidate_run')}`",
        f"- Comparable: {payload.get('comparable')}",
        f"- Comparable cost: {payload.get('comparable_cost')}",
    ]
    mismatches = payload.get("mismatches")
    if isinstance(mismatches, list) and mismatches:
        lines.append(f"- Mismatches: {', '.join(str(item) for item in mismatches)}")
    lines.extend(["", "| Arm | Metric | Delta |", "|---|---|---|"])
    deltas = payload.get("deltas")
    if isinstance(deltas, dict):
        for arm_id, values in sorted(deltas.items()):
            if not isinstance(values, dict):
                continue
            for metric, delta in sorted(values.items()):
                lines.append(f"| {arm_id} | {metric} | {'null' if delta is None else f'{delta:.6f}'} |")
    lines.append("")
    return "\n".join(lines)


def _run_eval(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.eval_command is None:
        parser.error("eval requires a subcommand")
    discovered = discover(os.environ, Path.home())
    if isinstance(discovered, Err):
        return _eval_error(discovered.error.code)
    paths = discovered.value
    if args.eval_command == "run":
        if not args.bundle.is_absolute():
            return _eval_error("INVALID_ARGUMENT")
        run_result = run_evaluation(
            paths,
            args.bundle,
            corpus_id=args.corpus,
            subset=args.subset,
            suite=args.suite,
            profile=args.profile,
        )
        if isinstance(run_result, Err):
            return _eval_error(run_result.error.code)
        stored = run_result.value
        if args.json:
            _print_json(
                {
                    "schema_version": 1,
                    "ok": True,
                    "command": "eval_run",
                    "result": {
                        "run_id": stored.run_id,
                        "receipt_digest": sha256_hex(stored.receipt_bytes),
                        "outcome": stored.receipt.outcome,
                    },
                    "error": None,
                }
            )
        else:
            print(f"run_id: {stored.run_id}")
            print(f"outcome: {stored.receipt.outcome}")
        return 0
    if args.eval_command == "report":
        report_result = report_evaluation(paths, args.run_id)
        if isinstance(report_result, Err):
            return _eval_error(report_result.error.code)
        stored = report_result.value
        if args.format == "json":
            _print_json(
                {
                    "schema_version": 1,
                    "ok": True,
                    "command": "eval_report",
                    "result": stored.receipt.to_dict(),
                    "error": None,
                }
            )
        else:
            sys.stdout.write(stored.report_markdown.decode("utf-8"))
        return 0
    if args.eval_command == "compare":
        compare_result = compare_evaluations(paths, args.base_run_id, args.candidate_run_id)
        if isinstance(compare_result, Err):
            return _eval_error(compare_result.error.code)
        payload = compare_result.value
        if args.format == "json":
            _print_json(
                {
                    "schema_version": 1,
                    "ok": True,
                    "command": "eval_compare",
                    "result": payload,
                    "error": None,
                }
            )
        else:
            sys.stdout.write(_comparison_markdown(payload))
        return 0
    parser.error("unknown eval subcommand")


def _dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.command is None:
        if args.version:
            return _print_version()
        parser.print_help()
        return 0
    if args.command == "version":
        return _print_version()
    if args.command == "doctor":
        return _run_doctor(args)
    if args.command == "init":
        return _run_init(args)
    if args.command == "vault":
        return _run_vault(args, parser)
    if args.command == "source":
        return _run_source(args, parser)
    if args.command == "knowledge":
        return _run_knowledge(args, parser)
    if args.command == "lint":
        args.knowledge_command = "lint"
        return _run_knowledge(args, parser)
    if args.command == "review":
        return _run_proposals_show(args)
    if args.command == "index":
        if args.index_command == "build":
            args.rebuild = bool(getattr(args, "rebuild", False))
            return _run_index_build(args)
        if args.index_command == "refresh":
            args.rebuild = False
            return _run_index_build(args)
        parser.error("index requires a subcommand")
    if args.command == "search":
        return _run_search(args)
    if args.command == "graph":
        return _run_graph(args, parser)
    if args.command == "compile":
        return _run_compile(args, parser)
    if args.command == "proposals":
        return _run_proposals(args, parser)
    if args.command == "apply":
        return _run_proposals_apply(args)
    if args.command == "recover":
        return _run_recover(args)
    if args.command == "sync":
        return _run_sync(args, parser)
    if args.command == "cache":
        return _run_cache(args, parser)
    if args.command == "eval":
        return _run_eval(args, parser)
    parser.error(f"unknown command: {args.command}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _dispatch(args, parser)
    except Exception:
        print("ERROR [INTERNAL] an internal error occurred", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
