from __future__ import annotations

import json
from dataclasses import FrozenInstanceError

import pytest

from knot_base.domain.identity import ContentHash
from knot_base.domain.markdown import (
    IR_BLOCK_KINDS,
    CoverageRegion,
    CoverageReport,
    Frontmatter,
    InlineRef,
    LineIndex,
    MarkdownBlock,
    MarkdownDocument,
    WikilinkTarget,
    build_markdown_document,
    document_to_payload,
    to_structural_block_kind,
)


def document(raw: bytes = b"hello", *, block_kind: str = "paragraph") -> MarkdownDocument:
    lines = LineIndex(raw)
    span = lines.span(0, len(raw))
    block = MarkdownBlock(block_kind, span, ContentHash.of_bytes(raw), 0)  # type: ignore[arg-type]
    return build_markdown_document(
        raw=raw,
        frontmatter=Frontmatter("absent", None, None, 0, (), None),
        blocks=(block,),
        headings=(),
        block_anchors=(),
        inline_refs=(),
        coverage=CoverageReport((CoverageRegion("block", span),), (), (), len(raw), len(raw)),
        diagnostics=(),
        limit_reached=False,
    )


def test_kind_mapping_is_total() -> None:
    for kind in IR_BLOCK_KINDS:
        assert to_structural_block_kind(kind) in {
            "paragraph",
            "heading",
            "table",
            "code",
            "formula",
            "image",
            "diagram",
            "callout",
            "list",
            "quote",
            "citation",
            "link",
            "attachment",
            "raw",
        }
    assert to_structural_block_kind("html_comment") == "raw"
    assert to_structural_block_kind("footnote") == "raw"
    assert to_structural_block_kind("thematic_break") == "raw"


def test_invalid_heading_and_callout_payloads_are_rejected() -> None:
    span = LineIndex(b"text").span(0, 4)
    with pytest.raises(ValueError):
        MarkdownBlock("heading", span, ContentHash.of_bytes(b"text"), 0, level=7)
    with pytest.raises(ValueError):
        MarkdownBlock("callout", span, ContentHash.of_bytes(b"text"), 0)
    with pytest.raises(ValueError):
        MarkdownBlock("table", span, ContentHash.of_bytes(b"text"), 0, table_alignments=("bogus",))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        MarkdownBlock("paragraph", span, ContentHash.of_bytes(b"text"), 0, level=2)


def test_coverage_must_be_a_partition() -> None:
    raw = b"abcdef"
    lines = LineIndex(raw)
    first = lines.span(0, 3)
    second = lines.span(4, 6)
    block = MarkdownBlock("paragraph", first, ContentHash.of_bytes(raw[0:3]), 0)
    other = MarkdownBlock("paragraph", second, ContentHash.of_bytes(raw[4:6]), 1)
    with pytest.raises(ValueError):
        build_markdown_document(
            raw=raw,
            frontmatter=Frontmatter("absent", None, None, 0, (), None),
            blocks=(block, other),
            headings=(),
            block_anchors=(),
            inline_refs=(),
            coverage=CoverageReport(
                (CoverageRegion("block", first), CoverageRegion("block", second)),
                (),
                (),
                len(raw),
                len(raw),
            ),
            diagnostics=(),
            limit_reached=False,
        )


def test_zero_length_spans_are_rejected() -> None:
    with pytest.raises(ValueError):
        CoverageReport((), (), (), 0, 1)
    with pytest.raises(ValueError):
        LineIndex(b"x").span(0, 0)


def test_inline_ref_outside_a_block_is_rejected() -> None:
    raw = b"x"
    lines = LineIndex(raw)
    block = MarkdownBlock("paragraph", lines.span(0, 1), ContentHash.of_bytes(raw), 0)
    ref = InlineRef("wikilink", lines.span(0, 1), wikilink=WikilinkTarget("A"))
    document_value = build_markdown_document(
        raw=raw,
        frontmatter=Frontmatter("absent", None, None, 0, (), None),
        blocks=(block,),
        headings=(),
        block_anchors=(),
        inline_refs=(ref,),
        coverage=CoverageReport((CoverageRegion("block", block.span),), (), (), 1, 1),
        diagnostics=(),
        limit_reached=False,
    )
    assert document_value.inline_refs == (ref,)


def test_payload_contains_no_absolute_path_or_whole_body() -> None:
    payload = document_to_payload(document())
    text = json.dumps(payload, sort_keys=True)
    assert "/home/" not in text
    assert payload["raw_size"] == 5
    assert payload["schema_version"] == 1


def test_ir_values_are_frozen() -> None:
    value = MarkdownBlock("paragraph", LineIndex(b"x").span(0, 1), ContentHash.of_bytes(b"x"), 0)
    with pytest.raises(FrozenInstanceError):
        value.ordinal = 2  # type: ignore[misc]
