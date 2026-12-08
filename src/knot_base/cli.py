"""Command-line edge for Knot Base.

Only this module prints user-facing command output. Application and domain code return
typed results; the CLI projects them to text/JSON and exit codes.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from knot_base.adapters.knowledge_graph import InMemoryKnowledgeGraph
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
from knot_base.application.retrieval_graph import bounded_path
from knot_base.application.retrieval_queries import RetrievalQueries
from knot_base.application.retrieval_snapshot import RetrievalSnapshot, build_retrieval_snapshot
from knot_base.application.source_import import import_source as run_import
from knot_base.application.source_import import stage_source
from knot_base.application.structure import StructureScanRequest, scan_structure
from knot_base.bootstrap import (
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
)
from knot_base.diagnostics import (
    DiagnosticSink,
    SystemClock,
    SystemIdFactory,
    configure_logging,
)
from knot_base.domain.compilation import (
    CompilationInput,
    CompilationLimits,
    DraftOutcome,
    ExistingArticle,
    StagedSource,
)
from knot_base.domain.compilation_codec import report_to_payload
from knot_base.domain.diagnostics import Diagnostic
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
from knot_base.domain.records import SourceRef
from knot_base.domain.results import Err, Error, Ok, Result
from knot_base.domain.retrieval import RetrievalLevel, RetrievalRequest
from knot_base.domain.retrieval_index import SearchOptions
from knot_base.domain.sources import build_source_manifest, source_id_for
from knot_base.domain.structure import DocumentTree
from knot_base.domain.tree_builder import build_document_tree
from knot_base.domain.vault import InventoryRules, VaultInventory
from knot_base.ports import StructuredDocumentParser
from knot_base.runtime.doctor import DoctorReport, inspect
from knot_base.runtime.paths import XdgPaths, discover, identify_vault
from knot_base.runtime.safe_read import read_selected_file
from knot_base.runtime.settings import Settings, load_settings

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

    vault = subparsers.add_parser("vault", help="read-only vault operations")
    vault_sub = vault.add_subparsers(dest="vault_command", metavar="SUBCOMMAND")

    inspect_parser = vault_sub.add_parser("inspect", help="inventory the vault without modifying it")
    inspect_parser.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
    inspect_parser.add_argument("--json", action="store_true")
    inspect_parser.add_argument("--verbose", action="store_true")
    inspect_parser.add_argument("--include-obsidian", action="store_true")
    inspect_parser.add_argument("--links", action="store_true", help="include link and asset counts")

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
    stage_parser.add_argument("--consent", action="append", default=[], metavar="SHA256")
    stage_parser.add_argument("--resume", action="store_true")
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
        child.add_argument("--exclude", action="append", default=[], metavar="OP_ID")
        child.add_argument("--reason", default=None)
        child.add_argument("--json", action="store_true")
        child.add_argument("--verbose", action="store_true")
        child.add_argument("--vault", type=Path, default=None, metavar="ABSOLUTE_PATH")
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
    return parser


def _print_version() -> int:
    version = distribution_version()
    if version is None:
        print(INSTALL_ERROR, file=sys.stderr)
        return 1
    print(version)
    return 0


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
        "checks": [{"id": check.id, "status": check.status, "code": check.code} for check in report.checks],
        "error": error,
    }


def _print_doctor_text(report: DoctorReport) -> None:
    for check in report.checks:
        suffix = f" ({check.code})" if check.code else ""
        print(f"{check.id}: {check.status}{suffix}")
    print("OK" if report.ok else f"FAILED ({report.error_code})")


def _run_doctor(args: argparse.Namespace) -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    verbose = bool(args.verbose)
    configure_logging(sys.stderr, verbose=verbose)
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    if verbose:
        sink.emit("command_started", "debug", operation="doctor")
    report = inspect(os.environ, Path.home(), args.vault, sys.platform)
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


def _search_payload(view: RetrievalSnapshot, response: object) -> dict[str, object]:
    from knot_base.domain.retrieval_index import SearchResponse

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
    command = "index_build"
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
            rebuild=bool(args.rebuild),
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
            _print_json(
                {
                    "schema_version": 1,
                    "ok": True,
                    "command": command,
                    "result": _search_payload(view, state),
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
    if args.vault_command == "inspect":
        return _run_vault_inspect(args)
    if args.vault_command == "parse":
        return _run_vault_parse(args)
    if args.vault_command == "structure":
        return _run_vault_structure(args)
    if args.vault_command == "ids":
        return _run_vault_ids(args)
    parser.error("vault requires a subcommand")


def _run_source(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.source_command == "import":
        return _run_source_import(args)
    parser.error("source requires a subcommand")


def _review_command_unavailable(command: str, args: argparse.Namespace, code: str = "UNAVAILABLE") -> int:
    clock = SystemClock()
    request_id = SystemIdFactory().new()
    configure_logging(sys.stderr, verbose=bool(getattr(args, "verbose", False)))
    sink = DiagnosticSink(sys.stderr, clock, request_id)
    return _finish_error(command, args, Error(code), str(request_id), sink)


def _run_proposals(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    command = f"proposals_{args.proposals_command}"
    if args.proposals_command is None:
        parser.error("proposals requires a subcommand")
    if args.proposals_command == "list":
        configure_logging(sys.stderr, verbose=bool(args.verbose))
        payload = {
            "schema_version": 1,
            "ok": True,
            "command": command,
            "result": {"proposals": [], "cursor": None},
            "error": None,
        }
        if args.json:
            _print_json(payload)
        else:
            print("proposals: none")
        return 0
    if args.proposals_command in {"show", "diff"}:
        return _review_command_unavailable(command, args, "NOT_FOUND")
    return _review_command_unavailable(command, args, "UNAVAILABLE")


def _run_recover(args: argparse.Namespace) -> int:
    return _review_command_unavailable("recover", args, "UNAVAILABLE")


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
    if args.command == "vault":
        return _run_vault(args, parser)
    if args.command == "source":
        return _run_source(args, parser)
    if args.command == "knowledge":
        return _run_knowledge(args, parser)
    if args.command == "index":
        if args.index_command == "build":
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
        return _review_command_unavailable("apply", args, "UNAVAILABLE")
    if args.command == "recover":
        return _run_recover(args)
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
