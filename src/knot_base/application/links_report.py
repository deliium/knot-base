"""Read-only link and asset report use case."""

from __future__ import annotations

from dataclasses import dataclass

from knot_base.domain.identity import NoteId, VaultRelativePath
from knot_base.domain.links import (
    AssetOwnership,
    LinkResolutionReport,
    build_asset_ownership,
    build_link_context,
    resolve_links,
)
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.vault import VaultInventory


@dataclass(frozen=True, slots=True)
class LinkReport:
    resolution: LinkResolutionReport
    ownership: AssetOwnership
    summary: dict[str, int]


def build_links_report(
    inventory: VaultInventory,
    documents: tuple[tuple[VaultRelativePath, MarkdownDocument], ...],
    identity_by_path: tuple[tuple[VaultRelativePath, NoteId], ...],
) -> LinkReport:
    context = build_link_context(inventory, documents)
    resolution = resolve_links(context, identity_by_path)
    ownership = build_asset_ownership(inventory, resolution)
    summary = {
        "resolved": sum(1 for link in resolution.resolved if link.target_kind in {"note", "attachment", "self"}),
        "broken": sum(1 for link in resolution.resolved if link.target_kind == "unresolved"),
        "ambiguous": sum(1 for link in resolution.resolved if link.target_kind == "ambiguous"),
        "case_mismatch": sum(1 for item in resolution.diagnostics if item.code == "case_mismatch_link"),
        "orphan_assets": len(ownership.orphan_attachments),
        "missing_assets": len(ownership.missing_attachments),
        "duplicate_basenames": len(ownership.duplicate_basenames),
    }
    return LinkReport(resolution, ownership, summary)
