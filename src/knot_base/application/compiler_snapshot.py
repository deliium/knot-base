"""Freeze one immutable compilation subject without writing anything.

The snapshot binds exact bytes, hashes, revision, checkout identity and policy to every
later decision. It reuses v1-02's Markdown IR/tree and v1-04's frozen retrieval view; it
never invents a structural node, note UUID or source identity.
"""

from __future__ import annotations

from knot_base.application.retrieval_snapshot import RetrievalSnapshot
from knot_base.domain.changes import CheckoutBinding
from knot_base.domain.compilation import (
    COMPILATION_SCHEMA_VERSION,
    COMPILER_VERSION,
    AssetExpectation,
    CompilationInput,
    CompilationLimits,
    CompilationSnapshot,
    ExistingArticle,
    FrozenElement,
    SnapshotKey,
    StagedSource,
    digest_payload,
)
from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.identity import (
    ContentHash,
    NoteId,
    Revision,
    SourceId,
    StructuralNodeId,
    VaultRelativePath,
)
from knot_base.domain.limits import MAX_HASH_BYTES, MAX_SOURCE_BYTES
from knot_base.domain.markdown import MarkdownBlock, MarkdownDocument
from knot_base.domain.results import Err, Ok, Result, err, ok
from knot_base.domain.sources import ImportCoverage, ImportedSource, build_source_manifest
from knot_base.domain.structure import DocumentTree, SourceSpan
from knot_base.ports import GuardedNoteReader, SourceByteReader, SourceImporter, StructuredDocumentParser

_ASSET_SUFFIXES = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".webp",
        ".avif",
        ".bmp",
        ".pdf",
        ".docx",
        ".xlsx",
        ".pptx",
        ".zip",
        ".mp3",
        ".mp4",
        ".webm",
        ".wav",
        ".csv",
        ".json",
        ".canvas",
    }
)
_OPAQUE_SUFFIXES = frozenset({".pdf", ".docx", ".xlsx", ".pptx", ".zip", ".bin"})
_SCHEME_PREFIXES = ("http://", "https://", "ftp://", "obsidian://", "file://", "data:")


def compilation_policy_digest(limits: CompilationLimits) -> ContentHash:
    payload = {
        "compiler_version": COMPILER_VERSION,
        "limits": {
            "max_subject_bytes": limits.max_subject_bytes,
            "max_elements": limits.max_elements,
            "max_assets": limits.max_assets,
            "max_total_asset_bytes": limits.max_total_asset_bytes,
            "max_topic_groups": limits.max_topic_groups,
            "max_new_notes": limits.max_new_notes,
            "max_retrieval_calls": limits.max_retrieval_calls,
            "max_changed_notes": limits.max_changed_notes,
            "max_patches": limits.max_patches,
        },
        "identity": "uuidv4-stable",
        "link_policy": "full-vault-relative",
        "classification": "heading-and-protected-runs",
    }
    return digest_payload(b"knot-base:compiler-policy:v1\x00", payload)


def _unique(values: tuple[VaultRelativePath, ...]) -> tuple[VaultRelativePath, ...]:
    return tuple(sorted(set(values)))


def _element(
    kind: str,
    span: SourceSpan,
    content_hash: ContentHash,
    *,
    nested: int | None,
    ordinal: int,
    source_ref: str,
    source_hash: ContentHash,
    note_id: NoteId | None,
    source_id: SourceId | None,
    node_id: StructuralNodeId | None,
) -> FrozenElement:
    return FrozenElement(
        source_ref=source_ref,
        source_hash=source_hash,
        note_id=note_id,
        source_id=source_id,
        node_id=node_id,
        parent_ordinal=nested,
        ordinal=ordinal,
        kind=kind,
        span=span,
        element_hash=content_hash,
    )


def _block_kind(block: MarkdownBlock) -> str:
    return block.kind


def _node_for(tree: DocumentTree | None, span: SourceSpan) -> StructuralNodeId | None:
    if tree is None:
        return None
    contained = [
        node
        for node in tree.nodes
        if node.node_type != "document"
        and node.span.start_byte <= span.start_byte
        and span.end_byte <= node.span.end_byte
    ]
    exact_blocks = [node for node in contained if node.node_type == "block" and node.span == span]
    if len(exact_blocks) == 1:
        return exact_blocks[0].node_id
    sections = [node for node in contained if node.node_type == "section"]
    if len(sections) == 1:
        return sections[0].node_id
    if not sections:
        return None
    smallest = min(node.span.byte_length for node in sections)
    candidates = [node for node in sections if node.span.byte_length == smallest]
    return candidates[0].node_id if len(candidates) == 1 else None


def _elements(
    raw: bytes,
    document: MarkdownDocument,
    tree: DocumentTree | None,
    *,
    source_ref: str,
    source_hash: ContentHash,
    note_id: NoteId | None,
    source_id: SourceId | None,
) -> tuple[FrozenElement, ...]:
    elements: list[FrozenElement] = []
    top: list[FrozenElement] = []
    frontmatter = document.frontmatter
    frontmatter_span = frontmatter.span
    if frontmatter_span is not None:
        top.append(
            _element(
                "frontmatter",
                frontmatter_span,
                ContentHash.of_bytes(raw[frontmatter_span.start_byte : frontmatter_span.end_byte]),
                nested=None,
                ordinal=0,
                source_ref=source_ref,
                source_hash=source_hash,
                note_id=note_id,
                source_id=source_id,
                node_id=None,
            )
        )
    offset = len(top)
    for block in document.blocks:
        top.append(
            _element(
                _block_kind(block),
                block.span,
                block.content_hash,
                nested=None,
                ordinal=block.ordinal + offset,
                source_ref=source_ref,
                source_hash=source_hash,
                note_id=note_id,
                source_id=source_id,
                node_id=_node_for(tree, block.span),
            )
        )
    nested: list[FrozenElement] = []
    for block in document.blocks:
        parent_ordinal = block.ordinal + offset
        for index, ref in enumerate(block.inline_refs):
            nested.append(
                _element(
                    f"inline_{ref.kind}",
                    ref.span,
                    ContentHash.of_bytes(raw[ref.span.start_byte : ref.span.end_byte]),
                    nested=parent_ordinal,
                    ordinal=len(top) + len(nested),
                    source_ref=source_ref,
                    source_hash=source_hash,
                    note_id=note_id,
                    source_id=source_id,
                    node_id=_node_for(tree, ref.span),
                )
            )
            if index >= 1023:
                break
    elements.extend(top)
    elements.extend(nested)
    return tuple(elements)


def _asset_target(ref: object) -> str | None:
    kind = getattr(ref, "kind", "")
    wikilink = getattr(ref, "wikilink", None)
    markdown = getattr(ref, "markdown_link", None)
    if kind in {"embed", "wikilink"} and wikilink is not None:
        return str(wikilink.path_part).split("#", 1)[0]
    if (
        kind in {"image", "markdown_link"}
        and markdown is not None
        and (kind == "image" or getattr(markdown, "is_image", False))
    ):
        return str(markdown.destination).split("#", 1)[0]
    return None


def _safe_relative(value: str) -> VaultRelativePath | None:
    if not value or value.startswith("/") or value.startswith("\\") or "\x00" in value:
        return None
    if value.lower().startswith(_SCHEME_PREFIXES):
        return None
    try:
        return VaultRelativePath(value)
    except ValueError:
        return None


def _join_note_path(note_path: VaultRelativePath, target: str) -> VaultRelativePath | None:
    parts = target.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return None
    return _safe_relative("/".join((*note_path.parts[:-1], *parts)))


def _suffix(path: VaultRelativePath) -> str:
    name = path.value.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def _resolve_asset_path(
    target: str,
    *,
    note_path: VaultRelativePath | None,
    inventory: tuple[VaultRelativePath, ...],
    staged: bool,
) -> VaultRelativePath | None:
    if staged:
        direct = _safe_relative(target)
        if direct is not None and direct in inventory:
            return direct
        return None
    candidates: list[VaultRelativePath] = []
    if note_path is not None:
        joined = _join_note_path(note_path, target)
        if joined is not None:
            candidates.append(joined)
    direct = _safe_relative(target)
    if direct is not None:
        candidates.append(direct)
    for candidate in candidates:
        if candidate in inventory:
            return candidate
    name = target.rsplit("/", 1)[-1]
    matches = [path for path in inventory if path.value.rsplit("/", 1)[-1] == name]
    return matches[0] if len(matches) == 1 else None


def _assets(
    document: MarkdownDocument,
    *,
    source_ref: str,
    note_path: VaultRelativePath | None,
    inventory: tuple[VaultRelativePath, ...],
    asset_hashes: dict[VaultRelativePath, ContentHash],
    guarded_reads: GuardedNoteReader,
    limits: CompilationLimits,
) -> tuple[tuple[AssetExpectation, ...], tuple[Diagnostic, ...], bool]:
    expectations: list[AssetExpectation] = []
    diagnostics: list[Diagnostic] = []
    seen: set[VaultRelativePath] = set()
    total = 0
    complete = True
    staged = note_path is None
    for block in document.blocks:
        for ref in block.inline_refs:
            target = _asset_target(ref)
            if target is None:
                continue
            suffix = (target.rsplit(".", 1)[-1] if "." in target else "").lower()
            if f".{suffix}" not in _ASSET_SUFFIXES:
                continue
            resolved = _resolve_asset_path(
                target,
                note_path=note_path,
                inventory=inventory,
                staged=staged,
            )
            if resolved is None:
                diagnostics.append(
                    Diagnostic("missing_attachment", "warning", span=ref.span, subject_ref=str(block.ordinal))
                )
                complete = False
                continue
            if resolved in seen:
                continue
            seen.add(resolved)
            content_hash = asset_hashes.get(resolved)
            size = 0
            verified = content_hash is not None
            if content_hash is None:
                read = guarded_reads.read(resolved, MAX_HASH_BYTES)
                if isinstance(read, Ok):
                    content_hash = ContentHash.of_bytes(read.value)
                    size = len(read.value)
                    verified = True
                else:
                    complete = False
                    diagnostics.append(
                        Diagnostic(
                            "hash_failed",
                            "warning",
                            path=resolved,
                            span=ref.span,
                            subject_ref=str(block.ordinal),
                        )
                    )
            else:
                size = _known_size(resolved, guarded_reads)
            total += max(size, 0)
            expectations.append(
                AssetExpectation(
                    path=resolved,
                    content_hash=content_hash,
                    size=size,
                    verified=verified,
                    opaque=_suffix(resolved) in _OPAQUE_SUFFIXES,
                    source_ref=source_ref,
                    diagnostic=None if verified else "missing_attachment",
                )
            )
            if len(expectations) >= limits.max_assets or total > limits.max_total_asset_bytes:
                diagnostics.append(Diagnostic("entry_limit_reached", "warning", path=resolved, subject_ref=source_ref))
                complete = False
                return tuple(expectations), tuple(diagnostics), complete
    return tuple(expectations), tuple(diagnostics), complete


def _known_size(path: VaultRelativePath, guarded_reads: GuardedNoteReader) -> int:
    read = guarded_reads.read(path, MAX_HASH_BYTES)
    return len(read.value) if isinstance(read, Ok) else 0


def _inventory_paths(view: RetrievalSnapshot) -> tuple[VaultRelativePath, ...]:
    context = view.knowledge.link_context
    if context is None:
        return ()
    return tuple(sorted({path for path, _entry in context.by_path}))


def _snapshot_key(
    *,
    request: CompilationInput,
    document: MarkdownDocument,
    elements: tuple[FrozenElement, ...],
    assets: tuple[AssetExpectation, ...],
    raw_hash: ContentHash,
    revision: Revision,
    retrieval_generation: str,
    git_head: str,
    checkout_binding: CheckoutBinding,
    policy_digest: ContentHash,
    importer_version: str,
    coverage: ImportCoverage | None,
) -> SnapshotKey:
    payload = {
        "schema": COMPILATION_SCHEMA_VERSION,
        "compiler": COMPILER_VERSION,
        "input": (
            {"kind": "existing", "note_id": str(request.note_id), "mode": request.identity_mode}
            if isinstance(request, ExistingArticle)
            else {"kind": "source", "source_id": str(request.source_id)}
        ),
        "raw_hash": raw_hash.value,
        "raw_size": document.raw_size,
        "parser": document.parser_version,
        "importer": importer_version,
        "revision": revision,
        "retrieval_generation": retrieval_generation,
        "git_head": git_head,
        "checkout": {
            "fingerprint": checkout_binding.fingerprint.value,
            "device": checkout_binding.device,
            "inode": checkout_binding.inode,
        },
        "policy": policy_digest.value,
        "elements": [
            [
                element.ordinal,
                element.parent_ordinal,
                element.kind,
                element.span.start_byte,
                element.span.end_byte,
                element.element_hash.value,
            ]
            for element in elements
        ],
        "assets": [
            [asset.path.value, asset.content_hash.value if asset.content_hash else None, asset.size, asset.verified]
            for asset in assets
        ],
        "coverage": (
            None
            if coverage is None
            else {
                "input_bytes": coverage.input_bytes,
                "converted_bytes": coverage.converted_bytes,
                "mapped": [list(span) for span in coverage.mapped_input_spans],
                "unmapped": [list(span) for span in coverage.unmapped_input_spans],
            }
        ),
    }
    return SnapshotKey(digest_payload(b"knot-base:compiler-snapshot:v1\x00", payload))


def _check_limits(raw: bytes, elements: tuple[FrozenElement, ...], limits: CompilationLimits) -> Result[None]:
    if len(raw) > limits.max_subject_bytes:
        return err("INVALID_ARGUMENT")
    if len(elements) > limits.max_elements:
        return err("INVALID_ARGUMENT")
    return ok(None)


def _existing(
    request: ExistingArticle,
    view: RetrievalSnapshot,
    parser: StructuredDocumentParser,
    guarded_reads: GuardedNoteReader,
    *,
    git_head: str,
    checkout_binding: CheckoutBinding,
    policy_digest: ContentHash,
    limits: CompilationLimits,
) -> Result[CompilationSnapshot]:
    note = view.note(request.note_id)
    if note is None:
        return err("NOT_FOUND")
    raw = view.raw(request.note_id)
    tree = view.tree(request.note_id)
    if raw is None:
        return err("NOT_FOUND")
    if tree is None:
        return err("UNAVAILABLE")
    parsed = parser.parse_document(note.path, raw)
    if isinstance(parsed, Err):
        return parsed
    document = parsed.value
    if document.raw_hash != ContentHash.of_bytes(raw):
        return err("STALE_REVISION")
    elements = _elements(
        raw,
        document,
        tree,
        source_ref=str(note.id),
        source_hash=note.snapshot_hash,
        note_id=note.id,
        source_id=None,
    )
    limited = _check_limits(raw, elements, limits)
    if isinstance(limited, Err):
        return limited
    asset_hashes = dict(view.knowledge.asset_hashes)
    inventory = _inventory_paths(view)
    assets, asset_diagnostics, assets_complete = _assets(
        document,
        source_ref=str(note.id),
        note_path=note.path,
        inventory=inventory,
        asset_hashes=asset_hashes,
        guarded_reads=guarded_reads,
        limits=limits,
    )
    diagnostics = (*document.diagnostics, *asset_diagnostics)
    complete = (
        document.raw_hash == note.snapshot_hash
        and not document.limit_reached
        and not any(item.severity in {"error", "blocking"} for item in diagnostics)
        and assets_complete
    )
    key = _snapshot_key(
        request=request,
        document=document,
        elements=elements,
        assets=assets,
        raw_hash=note.snapshot_hash,
        revision=view.revision,
        retrieval_generation=view.generation,
        git_head=git_head,
        checkout_binding=checkout_binding,
        policy_digest=policy_digest,
        importer_version="",
        coverage=None,
    )
    return ok(
        CompilationSnapshot(
            schema_version=COMPILATION_SCHEMA_VERSION,
            input=request,
            subject_ref=str(note.id),
            note_id=note.id,
            source_id=None,
            path=note.path,
            title=note.title,
            aliases=note.aliases,
            raw=raw,
            raw_hash=note.snapshot_hash,
            revision=view.revision,
            retrieval_generation=view.generation,
            git_head=git_head,
            checkout_binding=checkout_binding,
            policy_digest=policy_digest,
            parser_version=document.parser_version,
            importer_version="",
            elements=elements,
            assets=assets,
            document=document,
            tree=tree,
            import_coverage=None,
            inventory_paths=inventory,
            diagnostics=diagnostics,
            complete=complete,
            key=key,
            known_notes=tuple(
                sorted((note.note_id, note.path, note.title, note.aliases, note.raw_hash) for note in view.notes)
            ),
        )
    )


def _staged(
    request: StagedSource,
    view: RetrievalSnapshot,
    parser: StructuredDocumentParser,
    guarded_reads: GuardedNoteReader,
    source_reader: SourceByteReader,
    importer: SourceImporter,
    *,
    git_head: str,
    checkout_binding: CheckoutBinding,
    policy_digest: ContentHash,
    limits: CompilationLimits,
) -> Result[CompilationSnapshot]:
    fetched = source_reader.read_by_id(request.source_id, min(MAX_SOURCE_BYTES, limits.max_subject_bytes))
    if isinstance(fetched, Err):
        return fetched
    ref, raw = fetched.value
    imported = importer.import_source(ref, raw)
    if isinstance(imported, Err):
        return imported
    source: ImportedSource = imported.value
    document = source.document
    # Only Markdown and literal text have byte-identical converted input. Coarse HTML
    # conversions are diagnostic-only and cannot authorize an actionable draft.
    identical = document.raw_hash == ref.content_hash
    if not identical:
        from knot_base.domain.markdown import build_raw_document

        document = build_raw_document(raw)
    elements = _elements(
        raw,
        document,
        None,
        source_ref=str(ref.id),
        source_hash=ref.content_hash,
        note_id=None,
        source_id=ref.id,
    )
    limited = _check_limits(raw, elements, limits)
    if isinstance(limited, Err):
        return limited
    inventory = _inventory_paths(view)
    asset_hashes = dict(view.knowledge.asset_hashes)
    assets, asset_diagnostics, assets_complete = _assets(
        document,
        source_ref=str(ref.id),
        note_path=None,
        inventory=inventory,
        asset_hashes=asset_hashes,
        guarded_reads=guarded_reads,
        limits=limits,
    )
    first_heading = next((block.heading_text for block in document.blocks if block.kind == "heading"), None)
    frontmatter = parse_frontmatter(raw).frontmatter
    title = (first_heading or "").strip() or _frontmatter_title(frontmatter) or "Imported source"
    coverage = source.coverage
    diagnostics = (*source.diagnostics, *document.diagnostics, *asset_diagnostics)
    unmapped = bool(coverage.unmapped_input_spans)
    complete = (
        identical
        and not unmapped
        and not document.limit_reached
        and not any(item.severity in {"error", "blocking"} for item in diagnostics)
        and assets_complete
    )
    key = _snapshot_key(
        request=request,
        document=document,
        elements=elements,
        assets=assets,
        raw_hash=ref.content_hash,
        revision=view.revision,
        retrieval_generation=view.generation,
        git_head=git_head,
        checkout_binding=checkout_binding,
        policy_digest=policy_digest,
        importer_version=build_source_manifest(source).importer_version,
        coverage=coverage,
    )
    return ok(
        CompilationSnapshot(
            schema_version=COMPILATION_SCHEMA_VERSION,
            input=request,
            subject_ref=str(ref.id),
            note_id=None,
            source_id=ref.id,
            path=None,
            title=title,
            aliases=(),
            raw=raw,
            raw_hash=ref.content_hash,
            revision=view.revision,
            retrieval_generation=view.generation,
            git_head=git_head,
            checkout_binding=checkout_binding,
            policy_digest=policy_digest,
            parser_version=document.parser_version,
            importer_version=build_source_manifest(source).importer_version,
            elements=elements,
            assets=assets,
            document=document,
            tree=None,
            import_coverage=coverage,
            inventory_paths=inventory,
            diagnostics=diagnostics,
            complete=complete,
            key=key,
            known_notes=tuple(
                sorted((note.note_id, note.path, note.title, note.aliases, note.raw_hash) for note in view.notes)
            ),
        )
    )


def _frontmatter_title(frontmatter: object) -> str | None:
    entries = getattr(frontmatter, "entries", ())
    for entry in entries:
        if getattr(entry, "key", "") == "title" and getattr(entry, "scalar", None):
            return str(entry.scalar).strip()
    return None


def freeze_inputs(
    request: CompilationInput,
    view: RetrievalSnapshot,
    parser: StructuredDocumentParser,
    guarded_reads: GuardedNoteReader,
    source_reader: SourceByteReader,
    importer: SourceImporter,
    *,
    git_head: str,
    checkout_binding: CheckoutBinding,
    policy_digest: ContentHash,
    limits: CompilationLimits | None = None,
) -> Result[CompilationSnapshot]:
    if len(git_head) not in {40, 64} or any(char not in "0123456789abcdef" for char in git_head):
        return err("STALE_REVISION")
    active_limits = limits if limits is not None else CompilationLimits()
    if isinstance(request, ExistingArticle):
        return _existing(
            request,
            view,
            parser,
            guarded_reads,
            git_head=git_head,
            checkout_binding=checkout_binding,
            policy_digest=policy_digest,
            limits=active_limits,
        )
    return _staged(
        request,
        view,
        parser,
        guarded_reads,
        source_reader,
        importer,
        git_head=git_head,
        checkout_binding=checkout_binding,
        policy_digest=policy_digest,
        limits=active_limits,
    )


__all__ = ["compilation_policy_digest", "freeze_inputs"]
