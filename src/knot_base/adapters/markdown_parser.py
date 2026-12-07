"""Obsidian Markdown parser adapter.

Composes the pure frontmatter, block and inline scanners into the loss-aware IR. The
adapter performs no I/O, no writes and no resolution.
"""

from __future__ import annotations

from dataclasses import replace

from knot_base.domain.diagnostics import DiagnosticBag
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.inline import scan_inline_refs
from knot_base.domain.limits import MAX_NOTE_BYTES
from knot_base.domain.markdown import (
    CoverageRegion,
    CoverageReport,
    MarkdownDocument,
    build_markdown_document,
)
from knot_base.domain.markdown_scanner import scan_blocks
from knot_base.domain.results import Result, err, ok
from knot_base.domain.structure import SourceSpan

_PROTECTED = frozenset({"code", "diagram", "formula", "html_comment", "raw"})


class ObsidianMarkdownParser:
    """Bounded, loss-aware parser for Obsidian-flavoured Markdown."""

    def parse_document(self, path: VaultRelativePath, raw: bytes) -> Result[MarkdownDocument]:
        if len(raw) > MAX_NOTE_BYTES:
            return err("INVALID_ARGUMENT")

        frontmatter = parse_frontmatter(raw)
        block_scan = scan_blocks(raw, frontmatter.body_start)
        inline = scan_inline_refs(raw, block_scan.blocks)

        bag = DiagnosticBag()
        for diagnostic in (*frontmatter.diagnostics, *block_scan.diagnostics, *inline.diagnostics):
            bag.add(replace(diagnostic, path=path))

        exempt: list[SourceSpan] = list(inline.exempt_spans)
        for block in inline.blocks:
            if block.kind in _PROTECTED:
                exempt.append(block.span)
        exempt = sorted(set(exempt), key=lambda item: (item.start_byte, item.end_byte))

        regions: list[CoverageRegion] = []
        if frontmatter.frontmatter.span is not None:
            regions.append(CoverageRegion("frontmatter", frontmatter.frontmatter.span))
        regions.extend(CoverageRegion("block", block.span) for block in inline.blocks)

        coverage = CoverageReport(
            regions=tuple(regions),
            exempt_spans=tuple(exempt),
            unmapped_spans=(),
            total_bytes=len(raw),
            covered_bytes=len(raw),
        )
        try:
            document = build_markdown_document(
                raw=raw,
                frontmatter=frontmatter.frontmatter,
                blocks=inline.blocks,
                headings=block_scan.headings,
                block_anchors=block_scan.block_anchors,
                inline_refs=inline.inline_refs,
                coverage=coverage,
                diagnostics=bag.items(),
                limit_reached=block_scan.limit_reached,
            )
        except ValueError:
            return err("INTERNAL")
        return ok(document)
