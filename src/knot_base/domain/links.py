"""Read-only Obsidian link, embed and anchor resolution against the inventory."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast

from knot_base.domain.diagnostics import Diagnostic, DiagnosticCode
from knot_base.domain.identity import NoteId, VaultRelativePath
from knot_base.domain.markdown import InlineRef, MarkdownDocument, WikilinkTarget
from knot_base.domain.structure import AssetHash, SourceSpan
from knot_base.domain.vault import InventoryEntry, VaultInventory

LINK_SCHEMA_VERSION = 1
LinkTargetKind = Literal["note", "attachment", "unresolved", "ambiguous", "external", "source", "self"]
ResolutionMethod = Literal[
    "same_note",
    "exact_vault_path",
    "exact_relative_path",
    "basename_unique",
    "external_scheme",
    "source_namespace",
    "none",
]
AnchorStatus = Literal["none", "resolved", "missing", "unverified"]

_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "obsidian:", "ftp://", "file:")
_SOURCE_SCHEME = "source:"
_ATTACHMENT_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".svg",
        ".pdf",
        ".docx",
        ".txt",
        ".html",
        ".json",
        ".mp3",
        ".mp4",
        ".webm",
        ".canvas",
    }
)


@dataclass(frozen=True, slots=True)
class LinkContext:
    by_path: tuple[tuple[VaultRelativePath, InventoryEntry], ...]
    by_basename: tuple[tuple[str, tuple[VaultRelativePath, ...]], ...]
    documents: tuple[tuple[VaultRelativePath, MarkdownDocument], ...]


@dataclass(frozen=True, slots=True)
class ResolvedLink:
    source_path: VaultRelativePath
    ref_span: SourceSpan
    requested_target: str
    target_kind: LinkTargetKind
    target_path: VaultRelativePath | None
    target_note_id: NoteId | None
    method: ResolutionMethod
    anchor_status: AnchorStatus
    block_status: AnchorStatus
    is_embed: bool
    diagnostics: tuple[Diagnostic, ...] = ()
    candidate_paths: tuple[VaultRelativePath, ...] = ()


@dataclass(frozen=True, slots=True)
class LinkResolutionReport:
    resolved: tuple[ResolvedLink, ...]
    diagnostics: tuple[Diagnostic, ...]


def build_link_context(
    inventory: VaultInventory,
    documents: tuple[tuple[VaultRelativePath, MarkdownDocument], ...],
) -> LinkContext:
    entries = tuple(sorted((entry.path, entry) for entry in inventory.entries if entry.kind != "ignored"))
    names: dict[str, set[VaultRelativePath]] = {}
    for path, entry in entries:
        if entry.kind not in {"note", "attachment"}:
            continue
        name = path.value.rsplit("/", 1)[-1]
        names.setdefault(name, set()).add(path)
        if entry.kind == "note":
            stem = name.rsplit(".", 1)[0]
            names.setdefault(stem, set()).add(path)
    by_basename = tuple((key, tuple(sorted(values))) for key, values in sorted(names.items()))
    return LinkContext(entries, by_basename, tuple(sorted(documents)))


def _source_parent(source: VaultRelativePath) -> tuple[str, ...]:
    return source.parts[:-1]


def _is_external(target: str) -> bool:
    return target.lower().startswith(_EXTERNAL_SCHEMES)


def _is_source_link(target: str) -> bool:
    return target.lower().startswith(_SOURCE_SCHEME)


def _looks_like_attachment(target: str) -> bool:
    path = target.split("#", 1)[0]
    dot = path.rfind(".")
    return dot > 0 and path[dot:].lower() in _ATTACHMENT_EXTENSIONS


def _basename(target: str) -> str:
    return target.rsplit("/", 1)[-1]


def _relative_candidate(source: VaultRelativePath, target: str) -> VaultRelativePath | None:
    parts: list[str] = list(_source_parent(source))
    for segment in target.split("/"):
        if segment in {"", "."}:
            continue
        if segment == "..":
            if not parts:
                return None
            parts.pop()
        else:
            parts.append(segment)
    if not parts:
        return None
    try:
        return VaultRelativePath("/".join(parts))
    except ValueError:
        return None


def _unsafe(target: str) -> bool:
    if "\x00" in target or "\\" in target or target.startswith("/"):
        return True
    return any(segment == ".." for segment in target.split("/"))


def _diagnostic(code: str, source: VaultRelativePath, span: SourceSpan, target: str) -> Diagnostic:
    return Diagnostic(cast("DiagnosticCode", code), "warning", path=source, span=span, subject_ref=target)


def _resolve_anchor(
    document: MarkdownDocument | None,
    heading: str | None,
    block_id: str | None,
    source: VaultRelativePath,
    span: SourceSpan,
    target: str,
) -> tuple[AnchorStatus, AnchorStatus, list[Diagnostic]]:
    diagnostics: list[Diagnostic] = []
    heading_status: AnchorStatus = "none"
    block_status: AnchorStatus = "none"
    if heading:
        if document is None:
            heading_status = "unverified"
        elif any(item.text == heading or item.anchor == heading for item in document.headings):
            heading_status = "resolved"
        else:
            heading_status = "missing"
            diagnostics.append(_diagnostic("unresolved_heading_anchor", source, span, target))
    if block_id:
        if document is None:
            block_status = "unverified"
        elif any(anchor.block_id == block_id for anchor in document.block_anchors):
            block_status = "resolved"
        else:
            block_status = "missing"
            diagnostics.append(_diagnostic("unresolved_block_anchor", source, span, target))
    return heading_status, block_status, diagnostics


def _existing_path(path: VaultRelativePath, by_path: dict[str, InventoryEntry]) -> VaultRelativePath | None:
    if path.value in by_path:
        return path
    if not path.value.endswith(".md"):
        suffixed = VaultRelativePath(path.value + ".md")
        if suffixed.value in by_path:
            return suffixed
    return None


def _suffix_candidates(target: str, by_path: dict[str, InventoryEntry]) -> tuple[VaultRelativePath, ...]:
    candidates: list[VaultRelativePath] = []
    for value, entry in by_path.items():
        if entry.kind not in {"note", "attachment"}:
            continue
        if value == target or value.endswith("/" + target):
            candidates.append(VaultRelativePath(value))
    return tuple(sorted(candidates))


def _case_match(target: str, context: LinkContext) -> bool:
    folded = target.casefold()
    for path, _entry in context.by_path:
        name = path.value.rsplit("/", 1)[-1]
        if path.value.casefold() == folded or name.casefold() == folded or name.rsplit(".", 1)[0].casefold() == folded:
            return True
    return False


def _resolve(
    context: LinkContext,
    identity_by_path: dict[str, NoteId],
    source: VaultRelativePath,
    ref: InlineRef,
    target: str,
    heading: str | None,
    block_id: str | None,
    is_embed: bool,
) -> ResolvedLink:
    by_path = {path.value: entry for path, entry in context.by_path}
    documents = {path.value: document for path, document in context.documents}

    def result(
        kind: LinkTargetKind,
        path: VaultRelativePath | None,
        method: ResolutionMethod,
        diagnostics: tuple[Diagnostic, ...] = (),
        heading_status: AnchorStatus = "none",
        block_status: AnchorStatus = "none",
        candidate_paths: tuple[VaultRelativePath, ...] = (),
    ) -> ResolvedLink:
        return ResolvedLink(
            source,
            ref.span,
            target,
            kind,
            path,
            identity_by_path.get(path.value) if path is not None else None,
            method,
            heading_status,
            block_status,
            is_embed,
            diagnostics,
            candidate_paths,
        )

    if not target:
        heading_status, block_status, diagnostics = _resolve_anchor(
            documents.get(str(source)), heading, block_id, source, ref.span, target
        )
        return result("self", source, "same_note", tuple(diagnostics), heading_status, block_status)

    if _is_source_link(target):
        return result(
            "source",
            None,
            "source_namespace",
            (_diagnostic("source_link_unresolved_until_v1_03", source, ref.span, target),),
        )
    if _is_external(target):
        return result("external", None, "external_scheme")
    if _unsafe(target):
        return result(
            "unresolved",
            None,
            "none",
            (_diagnostic("unsafe_link_target", source, ref.span, target),),
        )

    explicit_relative = target.startswith(("./", "../"))
    candidates: tuple[VaultRelativePath, ...] = ()
    method: ResolutionMethod = "none"
    if explicit_relative:
        relative = _relative_candidate(source, target)
        if relative is None:
            return result(
                "unresolved",
                None,
                "none",
                (_diagnostic("unsafe_link_target", source, ref.span, target),),
            )
        existing = _existing_path(relative, by_path)
        if existing is not None:
            candidates = (existing,)
            method = "exact_relative_path"
    else:
        exact = _existing_path(VaultRelativePath(target), by_path)
        if exact is not None:
            candidates = (exact,)
            method = "exact_vault_path"
        else:
            relative = _relative_candidate(source, target)
            existing = _existing_path(relative, by_path) if relative is not None else None
            if existing is not None:
                candidates = (existing,)
                method = "exact_relative_path"
            else:
                suffix = _suffix_candidates(target, by_path)
                if len(suffix) == 1:
                    candidates = suffix
                    method = "exact_vault_path"
                elif len(suffix) > 1:
                    return result(
                        "ambiguous",
                        None,
                        "none",
                        (_diagnostic("ambiguous_link", source, ref.span, target),),
                        candidate_paths=tuple(sorted(suffix)),
                    )
                elif "/" not in target:
                    basename_map = dict(context.by_basename)
                    matches = basename_map.get(target, ())
                    if len(matches) == 1:
                        candidates = matches
                        method = "basename_unique"
                    elif len(matches) > 1:
                        return result(
                            "ambiguous",
                            None,
                            "none",
                            (_diagnostic("ambiguous_link", source, ref.span, target),),
                            candidate_paths=tuple(sorted(matches)),
                        )

    if not candidates:
        if _case_match(target, context):
            return result(
                "unresolved",
                None,
                "none",
                (_diagnostic("case_mismatch_link", source, ref.span, target),),
            )
        code = "missing_attachment" if _looks_like_attachment(target) else "missing_link_target"
        kind: LinkTargetKind = "attachment" if _looks_like_attachment(target) else "unresolved"
        return result(kind, None, "none", (_diagnostic(code, source, ref.span, target),))

    chosen = candidates[0]
    entry = by_path.get(chosen.value)
    if entry is None:
        return result("unresolved", None, "none")
    target_kind: LinkTargetKind = "note" if entry.kind == "note" else "attachment"
    heading_status, block_status, diagnostics = _resolve_anchor(
        documents.get(chosen.value), heading, block_id, source, ref.span, target
    )
    if is_embed and target_kind == "note":
        diagnostics.append(_diagnostic("transclusion_not_expanded", source, ref.span, target))
    return result(target_kind, chosen, method, tuple(diagnostics), heading_status, block_status)


def resolve_inline_ref(
    context: LinkContext,
    identity_by_path: tuple[tuple[VaultRelativePath, NoteId], ...],
    source: VaultRelativePath,
    ref: InlineRef,
) -> ResolvedLink:
    """Resolve exactly one inline reference against an already-built context."""

    identities = {path.value: note_id for path, note_id in identity_by_path}
    if ref.kind in {"wikilink", "embed"} and ref.wikilink is not None:
        target = ref.wikilink.path_part
        heading = ref.wikilink.heading
        block_id = ref.wikilink.block_id
        is_embed = ref.kind == "embed"
    elif ref.kind in {"markdown_link", "image"} and ref.markdown_link is not None:
        target = ref.markdown_link.destination
        heading = None
        block_id = None
        is_embed = ref.kind == "image"
    else:
        raise ValueError("inline reference is not resolvable")
    return _resolve(context, identities, source, ref, target, heading, block_id, is_embed)


def resolve_wikilink(
    context: LinkContext,
    identity_by_path: tuple[tuple[VaultRelativePath, NoteId], ...],
    source: VaultRelativePath,
    target: str,
    span: SourceSpan,
    *,
    heading: str | None = None,
    block_id: str | None = None,
) -> ResolvedLink:
    """Resolve one wikilink query without re-scanning the whole vault."""

    identities = {path.value: note_id for path, note_id in identity_by_path}
    ref = InlineRef(kind="wikilink", span=span, wikilink=WikilinkTarget(target, heading, block_id))
    return _resolve(context, identities, source, ref, target, heading, block_id, False)


def resolve_links(
    context: LinkContext,
    identity_by_path: tuple[tuple[VaultRelativePath, NoteId], ...],
) -> LinkResolutionReport:
    identities = {path.value: note_id for path, note_id in identity_by_path}
    resolved: list[ResolvedLink] = []
    diagnostics: list[Diagnostic] = []
    for source, document in context.documents:
        for ref in document.inline_refs:
            if ref.kind in {"wikilink", "embed"} and ref.wikilink is not None:
                target = ref.wikilink.path_part
                heading = ref.wikilink.heading
                block_id = ref.wikilink.block_id
                is_embed = ref.kind == "embed"
            elif ref.kind in {"markdown_link", "image"} and ref.markdown_link is not None:
                target = ref.markdown_link.destination
                heading = None
                block_id = None
                is_embed = ref.kind == "image"
            else:
                continue
            item = _resolve(context, identities, source, ref, target, heading, block_id, is_embed)
            resolved.append(item)
            diagnostics.extend(item.diagnostics)
    resolved.sort(key=lambda item: (item.source_path.value, item.ref_span.start_byte))
    diagnostics.sort(key=lambda item: item.sort_key())
    return LinkResolutionReport(tuple(resolved), tuple(diagnostics))


@dataclass(frozen=True, slots=True)
class AssetReference:
    asset_path: VaultRelativePath
    owner_path: VaultRelativePath
    ref_span: SourceSpan
    is_embed: bool
    resolved: bool


@dataclass(frozen=True, slots=True)
class AssetOwnership:
    references: tuple[AssetReference, ...]
    orphan_attachments: tuple[VaultRelativePath, ...]
    missing_attachments: tuple[str, ...]
    duplicate_basenames: tuple[str, ...]


def build_asset_ownership(inventory: VaultInventory, report: LinkResolutionReport) -> AssetOwnership:
    attachments = {entry.path.value for entry in inventory.entries if entry.kind == "attachment"}
    references: list[AssetReference] = []
    missing: set[str] = set()
    for link in report.resolved:
        if link.target_kind == "attachment" and link.target_path is not None:
            references.append(AssetReference(link.target_path, link.source_path, link.ref_span, link.is_embed, True))
        elif link.target_kind == "attachment" and link.target_path is None:
            missing.add(link.requested_target)
    referenced = {reference.asset_path.value for reference in references}
    orphans = tuple(sorted(VaultRelativePath(value) for value in attachments - referenced))
    duplicate = sorted(name for name, paths in dict(_basename_map(inventory)).items() if len(paths) > 1)
    references.sort(key=lambda item: (item.owner_path.value, item.ref_span.start_byte, item.asset_path.value))
    return AssetOwnership(tuple(references), orphans, tuple(sorted(missing)), tuple(duplicate))


def _basename_map(inventory: VaultInventory) -> tuple[tuple[str, tuple[VaultRelativePath, ...]], ...]:
    names: dict[str, set[VaultRelativePath]] = {}
    for entry in inventory.entries:
        if entry.kind != "attachment":
            continue
        name = entry.path.value.rsplit("/", 1)[-1]
        names.setdefault(name, set()).add(entry.path)
    return tuple((name, tuple(sorted(paths))) for name, paths in sorted(names.items()))


def asset_hashes_for_owners(
    inventory: VaultInventory,
    ownership: AssetOwnership,
    owner_paths: tuple[VaultRelativePath, ...],
) -> tuple[AssetHash, ...]:
    hashes = {entry.path.value: entry.content_hash for entry in inventory.entries}
    owners = {path.value for path in owner_paths}
    assets: dict[str, AssetHash] = {}
    for reference in ownership.references:
        if reference.owner_path.value not in owners:
            continue
        content_hash = hashes.get(reference.asset_path.value)
        if content_hash is None:
            continue
        assets[reference.asset_path.value] = AssetHash(reference.asset_path, content_hash)
    return tuple(sorted(assets.values()))
