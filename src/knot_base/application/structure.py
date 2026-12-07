"""Incremental structural scan orchestration.

The vault is read through a guarded port. Derived artifacts live only in the XDG store
supplied by composition; this module has no writer capability of its own.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from pathlib import Path

from knot_base.application.maintenance import load_checkpoint
from knot_base.domain.checkpoint import (
    CHECKPOINT_SCHEMA_VERSION,
    CheckpointRecord,
    ScanCheckpoint,
)
from knot_base.domain.diagnostics import Diagnostic, DiagnosticBag
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.git import GitState, intersects_paths
from knot_base.domain.identity import CacheKey, ContentHash, NoteId, VaultFingerprint, VaultRelativePath
from knot_base.domain.identity_report import classify_identities
from knot_base.domain.limits import MAX_MANIFEST_JSON_BYTES, MAX_NOTE_BYTES
from knot_base.domain.links import asset_hashes_for_owners, build_asset_ownership, build_link_context, resolve_links
from knot_base.domain.manifest import (
    NoteStructureManifest,
    StructuralArtifact,
    artifact_digest,
    artifact_from_payload,
    artifact_to_payload,
    build_artifact,
    locators_from_tree,
)
from knot_base.domain.markdown import (
    MARKDOWN_IR_SCHEMA_VERSION,
    OBSIDIAN_PARSER_VERSION,
    Frontmatter,
    MarkdownDocument,
    document_from_payload,
    document_to_payload,
)
from knot_base.domain.results import Ok, Result, err, ok
from knot_base.domain.structure import AssetHash
from knot_base.domain.tree_builder import build_document_tree
from knot_base.domain.vault import (
    InventoryDelta,
    VaultInventory,
    diff_inventories,
    inventory_digest,
    inventory_from_payload,
    inventory_to_payload,
)
from knot_base.ports import DerivedArtifactStore, GitProbe, GuardedNoteReader, StructuredDocumentParser

_ARTIFACT_SCHEMA_VERSION = 1
_RULES_DIGEST = "inventory-rules-v1"


@dataclass(frozen=True, slots=True)
class StructureScanRequest:
    vault_fingerprint: VaultFingerprint
    inventory: VaultInventory
    note_reader: GuardedNoteReader
    parser: StructuredDocumentParser
    artifact_store: DerivedArtifactStore
    checkpoint_store: DerivedArtifactStore | None = None
    full_rebuild: bool = False
    vault_root: Path | None = None
    git_probe: GitProbe | None = None
    previous_inventory: VaultInventory | None = None


@dataclass(frozen=True, slots=True)
class StructureScanResult:
    manifests: tuple[NoteStructureManifest, ...]
    parsed: int
    reused: int
    skipped: int
    failed: int
    diagnostics: tuple[Diagnostic, ...]
    checkpoint: ScanCheckpoint
    resumed: int = 0
    delta: InventoryDelta | None = None


def _path_digest(path: VaultRelativePath) -> str:
    return hashlib.sha256(path.value.encode("utf-8")).hexdigest()


def _artifact_key(path: VaultRelativePath, raw_hash: ContentHash) -> CacheKey:
    return CacheKey(f"structural/notes/{_path_digest(path)}/{raw_hash.value}/artifact")


def _parse_key(raw_hash: ContentHash) -> CacheKey:
    return CacheKey(f"parse/{raw_hash.value}/{MARKDOWN_IR_SCHEMA_VERSION}/{OBSIDIAN_PARSER_VERSION}/document")


def _attach_path(document: MarkdownDocument, path: VaultRelativePath) -> MarkdownDocument:
    return replace(
        document,
        diagnostics=tuple(replace(diagnostic, path=path) for diagnostic in document.diagnostics),
    )


def _checkpoint_key(vault: VaultFingerprint, digest: str) -> CacheKey:
    return CacheKey(f"checkpoints/{vault.value}/{digest}/scan")


def _decode_artifact(payload: dict[str, object] | None) -> tuple[StructuralArtifact, str] | None:
    if payload is None:
        return None
    try:
        artifact = artifact_from_payload(payload)
    except (ValueError, KeyError, TypeError):
        return None
    return artifact, artifact_digest(artifact)


def scan_structure(request: StructureScanRequest) -> Result[StructureScanResult]:
    bag = DiagnosticBag()
    previous_inventory = request.previous_inventory
    if previous_inventory is None:
        previous_payload = request.artifact_store.read_json(
            CacheKey(f"inventories/{request.vault_fingerprint.value}/inventory"),
            MAX_MANIFEST_JSON_BYTES,
        )
        if isinstance(previous_payload, Ok) and previous_payload.value is not None:
            try:
                previous_inventory = inventory_from_payload(previous_payload.value)
            except (ValueError, KeyError, TypeError):
                bag.add(Diagnostic("stale_inventory", "warning"))
    delta = diff_inventories(previous_inventory, request.inventory) if previous_inventory is not None else None
    notes = [entry for entry in request.inventory.entries if entry.kind == "note"]
    git_before: GitState | None = None
    if request.git_probe is not None and request.vault_root is not None:
        probed = request.git_probe.probe(request.vault_root)
        if isinstance(probed, Ok):
            git_before = probed.value
            if not git_before.available:
                bag.add(Diagnostic("git_unavailable", "info", subject_ref=git_before.reason))
            elif git_before.dirty and intersects_paths(git_before, tuple(entry.path for entry in notes)):
                bag.add(Diagnostic("dirty_worktree", "warning"))
        else:
            bag.add(Diagnostic("git_unavailable", "info", subject_ref=probed.error.code))
    raw_by_path: dict[str, bytes] = {}
    frontmatter: list[tuple[VaultRelativePath, Frontmatter]] = []
    failed = 0
    failed_paths: list[VaultRelativePath] = []
    for entry in notes:
        read = request.note_reader.read(entry.path, MAX_NOTE_BYTES)
        if not isinstance(read, Ok):
            failed += 1
            failed_paths.append(entry.path)
            bag.add(Diagnostic("unreadable_file", "warning", path=entry.path, subject_ref=read.error.code))
            continue
        raw = read.value
        content_hash = ContentHash.of_bytes(raw)
        if entry.content_hash is not None and content_hash != entry.content_hash:
            failed += 1
            failed_paths.append(entry.path)
            bag.add(Diagnostic("stale_inventory", "warning", path=entry.path))
            continue
        raw_by_path[entry.path.value] = raw
        frontmatter.append((entry.path, parse_frontmatter(raw).frontmatter))

    report = classify_identities(request.inventory, tuple(frontmatter))
    valid_ids = {
        finding.path.value: finding.note_id
        for finding in report.findings
        if finding.status == "valid" and finding.note_id is not None
    }

    loaded_checkpoint = load_checkpoint(
        request.artifact_store,
        request.vault_fingerprint,
        inventory_digest(request.inventory).value,
        bag=bag,
    )
    resumed_paths = (
        {record.path.value for record in loaded_checkpoint.value.completed}
        if isinstance(loaded_checkpoint, Ok) and loaded_checkpoint.value is not None
        else set()
    )
    manifests: list[NoteStructureManifest] = []
    completed: list[CheckpointRecord] = []
    parsed = 0
    reused = 0
    resumed = 0
    skipped = 0
    for entry in notes:
        note_raw = raw_by_path.get(entry.path.value)
        if note_raw is None:
            continue
        note_id = valid_ids.get(entry.path.value)
        if note_id is None:
            skipped += 1
            continue
        key = _artifact_key(entry.path, ContentHash.of_bytes(note_raw))
        if not request.full_rebuild:
            cached = request.artifact_store.read_json(key, MAX_MANIFEST_JSON_BYTES)
            if isinstance(cached, Ok):
                decoded = _decode_artifact(cached.value)
                if decoded is not None:
                    artifact, digest = decoded
                    manifest = artifact.manifest
                    current_assets = _current_asset_hashes(request.inventory, manifest.asset_hashes)
                    if (
                        manifest.note_id == note_id
                        and manifest.raw_hash == ContentHash.of_bytes(note_raw)
                        and manifest.path == entry.path
                        and current_assets == manifest.asset_hashes
                    ):
                        manifests.append(manifest)
                        completed.append(CheckpointRecord(entry.path, str(key), digest))
                        reused += 1
                        if entry.path.value in resumed_paths:
                            resumed += 1
                        continue

        document: MarkdownDocument | None = None
        parse_key = _parse_key(ContentHash.of_bytes(note_raw))
        cached_parse = request.artifact_store.read_json(parse_key, MAX_MANIFEST_JSON_BYTES)
        if isinstance(cached_parse, Ok) and cached_parse.value is not None:
            try:
                document = _attach_path(document_from_payload(cached_parse.value), entry.path)
            except (ValueError, TypeError, KeyError):
                document = None
        if document is None:
            parsed_document = request.parser.parse_document(entry.path, note_raw)
            if not isinstance(parsed_document, Ok):
                failed += 1
                failed_paths.append(entry.path)
                bag.add(
                    Diagnostic(
                        "unreadable_file",
                        "warning",
                        path=entry.path,
                        subject_ref=parsed_document.error.code,
                    )
                )
                continue
            document = parsed_document.value
            pathless = replace(
                document,
                diagnostics=tuple(replace(diagnostic, path=None) for diagnostic in document.diagnostics),
            )
            request.artifact_store.write_json(
                parse_key,
                document_to_payload(pathless),
                max_bytes=MAX_MANIFEST_JSON_BYTES,
            )
        built = build_document_tree(document, note_raw, note_id)
        if built.tree is None:
            bag.extend(built.diagnostics)
            continue
        asset_hashes = _asset_hashes_for_note(request.inventory, document, entry.path)
        artifact = build_artifact(
            entry.path,
            document,
            built.tree,
            locators_from_tree(built.tree, document),
            (*document.diagnostics, *built.diagnostics),
            asset_hashes,
        )
        payload = artifact_to_payload(artifact)
        payload["artifact_schema_version"] = _ARTIFACT_SCHEMA_VERSION
        written = request.artifact_store.write_json(key, payload, max_bytes=MAX_MANIFEST_JSON_BYTES)
        if not isinstance(written, Ok):
            failed += 1
            bag.add(Diagnostic("cache_corrupt", "warning", path=entry.path, subject_ref=written.error.code))
            continue
        manifests.append(artifact.manifest)
        completed.append(CheckpointRecord(entry.path, str(key), artifact_digest(artifact)))
        bag.extend(document.diagnostics)
        bag.extend(built.diagnostics)
        parsed += 1

    checkpoint = ScanCheckpoint(
        CHECKPOINT_SCHEMA_VERSION,
        request.vault_fingerprint.value,
        inventory_digest(request.inventory).value,
        OBSIDIAN_PARSER_VERSION,
        _RULES_DIGEST,
        tuple(sorted(completed, key=lambda item: item.path.value)),
        tuple(sorted(failed_paths)),
    )
    if request.checkpoint_store is not None:
        from knot_base.domain.checkpoint import checkpoint_to_payload

        request.checkpoint_store.write_json(
            _checkpoint_key(request.vault_fingerprint, checkpoint.inventory_digest),
            checkpoint_to_payload(checkpoint),
            max_bytes=MAX_MANIFEST_JSON_BYTES,
        )

    request.artifact_store.write_json(
        CacheKey(f"inventories/{request.vault_fingerprint.value}/inventory"),
        inventory_to_payload(request.inventory),
        max_bytes=MAX_MANIFEST_JSON_BYTES,
    )
    manifests.sort(key=lambda item: item.path.value)
    if request.git_probe is not None and request.vault_root is not None and git_before is not None:
        after = request.git_probe.probe(request.vault_root)
        if (
            isinstance(after, Ok)
            and after.value.available
            and git_before.available
            and after.value.head != git_before.head
        ):
            return err("STALE_REVISION")
    return ok(
        StructureScanResult(
            tuple(manifests),
            parsed,
            reused,
            skipped,
            failed,
            bag.items(),
            checkpoint,
            resumed,
            delta,
        )
    )


def _current_asset_hashes(inventory: VaultInventory, previous: tuple[AssetHash, ...]) -> tuple[AssetHash, ...]:
    current = {entry.path.value: entry.content_hash for entry in inventory.entries}
    values: list[AssetHash] = []
    for asset in previous:
        content_hash = current.get(asset.path.value)
        if content_hash is None:
            return ()
        values.append(AssetHash(asset.path, content_hash))
    return tuple(sorted(values))


def _asset_hashes_for_note(
    inventory: VaultInventory,
    document: MarkdownDocument,
    owner: VaultRelativePath,
) -> tuple[AssetHash, ...]:
    context = build_link_context(inventory, ((owner, document),))
    report = resolve_links(context, ())
    ownership = build_asset_ownership(inventory, report)
    return asset_hashes_for_owners(inventory, ownership, (owner,))


def require_note_id(note_id: NoteId | None) -> Result[NoteId]:
    if note_id is None:
        return err("IDENTITY_CONFLICT")
    return ok(note_id)
