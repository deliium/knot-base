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
from collections.abc import Sequence
from pathlib import Path

from knot_base.application.identity_plan import build_identity_plan, publish_identity_drafts
from knot_base.application.inventory import scan_inventory
from knot_base.application.links_report import build_links_report
from knot_base.application.maintenance import prune_structural_cache
from knot_base.application.source_import import import_source as run_import
from knot_base.application.source_import import stage_source
from knot_base.application.structure import StructureScanRequest, scan_structure
from knot_base.bootstrap import (
    compose_data_store,
    compose_derived_store,
    compose_git_probe,
    compose_importers,
    compose_inventory_provider,
    compose_note_reader,
    compose_parser,
    compose_source_store,
)
from knot_base.diagnostics import (
    DiagnosticSink,
    SystemClock,
    SystemIdFactory,
    configure_logging,
)
from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.identity import CacheKey, ContentHash, NoteId, VaultFingerprint, VaultRelativePath
from knot_base.domain.limits import MAX_MANIFEST_JSON_BYTES, MAX_NOTE_BYTES, MAX_SOURCE_BYTES
from knot_base.domain.markdown import Frontmatter, MarkdownDocument
from knot_base.domain.records import SourceRef
from knot_base.domain.results import Err, Error, Ok, Result
from knot_base.domain.sources import build_source_manifest, source_id_for
from knot_base.domain.structure import DocumentTree
from knot_base.domain.tree_builder import build_document_tree
from knot_base.domain.vault import InventoryRules, VaultInventory
from knot_base.ports import StructuredDocumentParser
from knot_base.runtime.doctor import DoctorReport, inspect
from knot_base.runtime.paths import XdgPaths, discover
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


def _dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.version:
        return _print_version()
    if args.command is None:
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
