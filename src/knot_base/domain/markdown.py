"""Loss-aware Obsidian Markdown intermediate representation.

Source bytes remain authoritative. Every value here is derived, immutable and free of
host paths; blocks, headings and inline references all point at half-open UTF-8 byte
spans so a caller can recover the exact original slice.
"""

from __future__ import annotations

import bisect
import hashlib
from dataclasses import dataclass, field
from typing import Literal

from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.identity import ContentHash, VaultRelativePath
from knot_base.domain.structure import (
    NewlineStyle,
    SourceSpan,
    StructuralBlockKind,
    detect_newline_style,
)

MARKDOWN_IR_SCHEMA_VERSION = 1
OBSIDIAN_PARSER_VERSION = "obsidian-md-v1"

IrBlockKind = Literal[
    "heading",
    "paragraph",
    "list",
    "table",
    "code",
    "formula",
    "image",
    "diagram",
    "callout",
    "quote",
    "citation",
    "link",
    "attachment",
    "raw",
    "html_comment",
    "footnote",
    "thematic_break",
]
IR_BLOCK_KINDS = frozenset(
    {
        "heading",
        "paragraph",
        "list",
        "table",
        "code",
        "formula",
        "image",
        "diagram",
        "callout",
        "quote",
        "citation",
        "link",
        "attachment",
        "raw",
        "html_comment",
        "footnote",
        "thematic_break",
    }
)

TableAlignment = Literal["none", "left", "center", "right"]
TABLE_ALIGNMENTS = frozenset({"none", "left", "center", "right"})


def to_structural_block_kind(kind: IrBlockKind) -> StructuralBlockKind:
    """Total mapping from the richer IR vocabulary to v1-01 structural kinds."""

    if kind in {"html_comment", "footnote", "thematic_break"}:
        return "raw"
    if kind in IR_BLOCK_KINDS:
        return kind  # type: ignore[return-value]
    raise ValueError("unknown IR block kind")


@dataclass(frozen=True, slots=True)
class WikilinkTarget:
    path_part: str
    heading: str | None = None
    block_id: str | None = None
    alias: str | None = None


@dataclass(frozen=True, slots=True)
class MarkdownLinkTarget:
    text: str
    destination: str
    title: str | None = None
    is_image: bool = False


InlineRefKind = Literal[
    "wikilink",
    "embed",
    "markdown_link",
    "image",
    "citation",
    "footnote_ref",
    "math_inline",
    "autolink",
]


@dataclass(frozen=True, slots=True)
class InlineRef:
    kind: InlineRefKind
    span: SourceSpan
    wikilink: WikilinkTarget | None = None
    markdown_link: MarkdownLinkTarget | None = None
    citation_key: str | None = None
    citation_locator: str | None = None
    footnote_label: str | None = None

    def __post_init__(self) -> None:
        if self.span.end_byte <= self.span.start_byte:
            raise ValueError("inline reference span must be nonempty")
        if self.kind in {"wikilink", "embed"} and self.wikilink is None:
            raise ValueError("wikilink references require a target")
        if self.kind in {"markdown_link", "image"} and self.markdown_link is None:
            raise ValueError("markdown references require a target")
        if self.kind == "citation" and not self.citation_key:
            raise ValueError("citation references require a key")
        if self.kind == "footnote_ref" and not self.footnote_label:
            raise ValueError("footnote references require a label")


@dataclass(frozen=True, slots=True)
class MarkdownBlock:
    kind: IrBlockKind
    span: SourceSpan
    content_hash: ContentHash
    ordinal: int
    level: int | None = None
    heading_text: str | None = None
    anchor: str | None = None
    block_id: str | None = None
    fence_info: str | None = None
    table_alignments: tuple[TableAlignment, ...] = ()
    callout_type: str | None = None
    inline_refs: tuple[InlineRef, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in IR_BLOCK_KINDS:
            raise ValueError("unknown IR block kind")
        if self.span.end_byte <= self.span.start_byte:
            raise ValueError("block span must be nonempty")
        if self.ordinal < 0:
            raise ValueError("block ordinal must be nonnegative")
        if self.kind == "heading":
            if self.level is None or not 1 <= self.level <= 6:
                raise ValueError("heading blocks require a level in 1..6")
        elif self.level is not None:
            raise ValueError("only heading blocks may carry a level")
        if self.kind == "table":
            if not self.table_alignments:
                raise ValueError("table blocks require alignment values")
            if any(value not in TABLE_ALIGNMENTS for value in self.table_alignments):
                raise ValueError("unknown table alignment")
        elif self.table_alignments:
            raise ValueError("only table blocks may carry alignments")
        if self.kind == "callout":
            if self.callout_type is None:
                raise ValueError("callout blocks require a type")
        elif self.callout_type is not None:
            raise ValueError("only callout blocks may carry a type")
        if self.heading_text is not None and self.kind != "heading":
            raise ValueError("only heading blocks may carry heading text")
        if self.anchor is not None and self.kind != "heading":
            raise ValueError("only heading blocks may carry an anchor")


@dataclass(frozen=True, slots=True)
class HeadingRecord:
    level: int
    text: str
    anchor: str
    span: SourceSpan
    setext: bool
    block_id: str | None = None

    def __post_init__(self) -> None:
        if not 1 <= self.level <= 6:
            raise ValueError("heading level must be in 1..6")
        if not self.anchor:
            raise ValueError("heading anchor is required")


@dataclass(frozen=True, slots=True)
class BlockAnchor:
    block_id: str
    span: SourceSpan

    def __post_init__(self) -> None:
        if not self.block_id or len(self.block_id) > 64:
            raise ValueError("block id is invalid")


FrontmatterStatus = Literal["absent", "parsed", "unparseable", "too_large"]
FrontmatterKind = Literal["scalar", "sequence", "mapping", "block_scalar", "null", "unsupported"]


@dataclass(frozen=True, slots=True)
class FrontmatterEntry:
    key: str
    kind: FrontmatterKind
    span: SourceSpan
    scalar: str | None = None
    items: tuple[str, ...] = ()
    mapping_keys: tuple[str, ...] = ()
    value_span: SourceSpan | None = None
    quoted: bool = False
    key_span: SourceSpan | None = None

    def __post_init__(self) -> None:
        if not self.key:
            raise ValueError("frontmatter key is required")
        if self.kind not in {"scalar", "sequence", "mapping", "block_scalar", "null", "unsupported"}:
            raise ValueError("unknown frontmatter entry kind")


@dataclass(frozen=True, slots=True)
class Frontmatter:
    status: FrontmatterStatus
    span: SourceSpan | None
    raw_hash: ContentHash | None
    body_start: int
    entries: tuple[FrontmatterEntry, ...]
    id_value: str | None
    insertion_offset: int | None = None

    def __post_init__(self) -> None:
        if self.status not in {"absent", "parsed", "unparseable", "too_large"}:
            raise ValueError("unknown frontmatter status")
        if self.status == "absent":
            if self.span is not None or self.body_start != 0:
                raise ValueError("absent frontmatter has no region and starts at byte zero")
            return
        if self.span is None:
            raise ValueError("present frontmatter requires a region")
        if self.body_start != self.span.end_byte:
            raise ValueError("frontmatter body must start after its region")


@dataclass(frozen=True, slots=True)
class CoverageRegion:
    kind: Literal["frontmatter", "block"]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class CoverageReport:
    regions: tuple[CoverageRegion, ...]
    exempt_spans: tuple[SourceSpan, ...]
    unmapped_spans: tuple[SourceSpan, ...]
    total_bytes: int
    covered_bytes: int

    def __post_init__(self) -> None:
        if self.total_bytes < 0 or self.covered_bytes < 0:
            raise ValueError("coverage byte counts must be nonnegative")
        if self.covered_bytes != self.total_bytes:
            raise ValueError("coverage must account for every byte")
        if self.total_bytes == 0:
            if self.regions:
                raise ValueError("zero-byte documents have no coverage regions")
            return
        if not self.regions:
            raise ValueError("nonempty documents require coverage regions")
        cursor = 0
        for region in self.regions:
            if region.span.start_byte != cursor:
                raise ValueError("coverage regions must be contiguous and ordered")
            if region.span.end_byte <= region.span.start_byte:
                raise ValueError("coverage regions must be nonempty")
            cursor = region.span.end_byte
        if cursor != self.total_bytes:
            raise ValueError("coverage regions must end at the document size")
        for span in (*self.exempt_spans, *self.unmapped_spans):
            if span.end_byte > self.total_bytes:
                raise ValueError("an auxiliary span is outside the document")
            if not any(
                region.span.start_byte <= span.start_byte and span.end_byte <= region.span.end_byte
                for region in self.regions
            ):
                raise ValueError("an auxiliary span must lie inside a coverage region")
        if list(self.exempt_spans) != sorted(self.exempt_spans, key=lambda item: item.start_byte):
            raise ValueError("exempt spans must be sorted")


@dataclass(frozen=True, slots=True)
class MarkdownDocument:
    schema_version: int
    parser_version: str
    raw_hash: ContentHash
    raw_size: int
    newline_style: NewlineStyle
    frontmatter: Frontmatter
    blocks: tuple[MarkdownBlock, ...]
    headings: tuple[HeadingRecord, ...]
    block_anchors: tuple[BlockAnchor, ...]
    inline_refs: tuple[InlineRef, ...]
    coverage: CoverageReport
    diagnostics: tuple[Diagnostic, ...]
    limit_reached: bool

    def __post_init__(self) -> None:
        if self.schema_version != MARKDOWN_IR_SCHEMA_VERSION:
            raise ValueError("unsupported Markdown IR schema version")
        if not self.parser_version.strip():
            raise ValueError("parser version is required")
        if self.raw_size < 0:
            raise ValueError("document size must be nonnegative")
        if [block.ordinal for block in self.blocks] != list(range(len(self.blocks))):
            raise ValueError("block ordinals must be contiguous from zero")
        previous_end = self.frontmatter.body_start
        for block in self.blocks:
            if block.span.start_byte != previous_end:
                raise ValueError("blocks must partition the body contiguously")
            previous_end = block.span.end_byte
        if previous_end != self.raw_size:
            raise ValueError("blocks must end at the document size")
        if self.frontmatter.span is not None:
            if self.frontmatter.span.start_byte != 0:
                raise ValueError("frontmatter must start at byte zero")
            if self.frontmatter.span.end_byte != self.frontmatter.body_start:
                raise ValueError("frontmatter region must end at the body start")
        self._validate_headings()
        self._validate_inline_refs()
        self._validate_coverage()

    def _validate_headings(self) -> None:
        if list(self.headings) != sorted(self.headings, key=lambda item: item.span.start_byte):
            raise ValueError("headings must be sorted by source position")
        heading_spans = {
            (block.span.start_byte, block.span.end_byte) for block in self.blocks if block.kind == "heading"
        }
        for heading in self.headings:
            if (heading.span.start_byte, heading.span.end_byte) not in heading_spans:
                raise ValueError("every heading record must belong to a heading block")

    def _validate_inline_refs(self) -> None:
        if list(self.inline_refs) != sorted(self.inline_refs, key=lambda item: item.span.start_byte):
            raise ValueError("inline references must be sorted by source position")
        spans = [(block.span.start_byte, block.span.end_byte) for block in self.blocks]
        for ref in self.inline_refs:
            if not any(start <= ref.span.start_byte and ref.span.end_byte <= end for start, end in spans):
                raise ValueError("every inline reference must lie inside one block")

    def _validate_coverage(self) -> None:
        coverage = self.coverage
        expected: list[CoverageRegion] = []
        if self.frontmatter.span is not None:
            expected.append(CoverageRegion("frontmatter", self.frontmatter.span))
        expected.extend(CoverageRegion("block", block.span) for block in self.blocks)
        if coverage.regions != tuple(expected):
            raise ValueError("coverage regions must match frontmatter and blocks exactly")
        if coverage.total_bytes != self.raw_size:
            raise ValueError("coverage size must match the document size")


@dataclass(frozen=True, slots=True)
class LineIndex:
    """The only sanctioned byte/line/column arithmetic for source spans."""

    raw: bytes
    _starts: tuple[int, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.raw, bytes):
            raise ValueError("line index requires bytes")
        object.__setattr__(self, "_starts", self._compute_starts())

    def _compute_starts(self) -> tuple[int, ...]:
        starts = [0]
        index = 0
        size = len(self.raw)
        while index < size:
            byte = self.raw[index]
            if byte == 13:
                index += 2 if index + 1 < size and self.raw[index + 1] == 10 else 1
                starts.append(index)
            elif byte == 10:
                index += 1
                starts.append(index)
            else:
                index += 1
        return tuple(starts)

    def line_starts(self) -> tuple[int, ...]:
        return self._starts

    def line_of(self, byte_offset: int) -> int:
        return self._locate(byte_offset)[0]

    def position(self, byte_offset: int) -> tuple[int, int]:
        starts = self.line_starts()
        index = bisect.bisect_right(starts, byte_offset) - 1
        if index < 0:
            index = 0
        line_start = starts[index]
        text = self.raw[line_start:byte_offset].decode("utf-8", errors="replace")
        return index + 1, len(text)

    def _locate(self, byte_offset: int) -> tuple[int, int]:
        return self.position(byte_offset)

    def span(self, start: int, end: int) -> SourceSpan:
        if start < 0 or end <= start or end > len(self.raw):
            raise ValueError("source span bounds are invalid")
        start_line, start_column = self.position(start)
        end_line, end_column = self.position(end)
        return SourceSpan(start, end, start_line, end_line, start_column, end_column)


def _span_payload(span: SourceSpan | None) -> dict[str, int] | None:
    if span is None:
        return None
    return {
        "start_byte": span.start_byte,
        "end_byte": span.end_byte,
        "start_line": span.start_line,
        "end_line": span.end_line,
        "start_column": span.start_column,
        "end_column": span.end_column,
    }


def _inline_payload(ref: InlineRef) -> dict[str, object]:
    payload: dict[str, object] = {"kind": ref.kind, "span": _span_payload(ref.span)}
    if ref.wikilink is not None:
        payload["wikilink"] = {
            "path": ref.wikilink.path_part,
            "heading": ref.wikilink.heading,
            "block_id": ref.wikilink.block_id,
            "alias": ref.wikilink.alias,
        }
    if ref.markdown_link is not None:
        payload["markdown_link"] = {
            "text": ref.markdown_link.text,
            "destination": ref.markdown_link.destination,
            "title": ref.markdown_link.title,
            "is_image": ref.markdown_link.is_image,
        }
    if ref.citation_key is not None:
        payload["citation_key"] = ref.citation_key
    if ref.citation_locator is not None:
        payload["citation_locator"] = ref.citation_locator
    if ref.footnote_label is not None:
        payload["footnote_label"] = ref.footnote_label
    return payload


def document_to_payload(document: MarkdownDocument) -> dict[str, object]:
    return {
        "schema_version": document.schema_version,
        "parser_version": document.parser_version,
        "raw_hash": document.raw_hash.value,
        "raw_size": document.raw_size,
        "newline_style": document.newline_style,
        "frontmatter": {
            "status": document.frontmatter.status,
            "span": _span_payload(document.frontmatter.span),
            "raw_hash": document.frontmatter.raw_hash.value if document.frontmatter.raw_hash else None,
            "body_start": document.frontmatter.body_start,
            "id_value": document.frontmatter.id_value,
            "entries": [
                {
                    "key": entry.key,
                    "kind": entry.kind,
                    "span": _span_payload(entry.span),
                    "scalar": entry.scalar,
                    "items": list(entry.items),
                    "mapping_keys": list(entry.mapping_keys),
                    "value_span": _span_payload(entry.value_span),
                    "quoted": entry.quoted,
                }
                for entry in document.frontmatter.entries
            ],
        },
        "blocks": [
            {
                "kind": block.kind,
                "span": _span_payload(block.span),
                "content_hash": block.content_hash.value,
                "ordinal": block.ordinal,
                "level": block.level,
                "heading_text": block.heading_text,
                "anchor": block.anchor,
                "block_id": block.block_id,
                "fence_info": block.fence_info,
                "table_alignments": list(block.table_alignments),
                "callout_type": block.callout_type,
                "inline_refs": [_inline_payload(ref) for ref in block.inline_refs],
            }
            for block in document.blocks
        ],
        "headings": [
            {
                "level": heading.level,
                "text": heading.text,
                "anchor": heading.anchor,
                "span": _span_payload(heading.span),
                "setext": heading.setext,
                "block_id": heading.block_id,
            }
            for heading in document.headings
        ],
        "block_anchors": [
            {"block_id": anchor.block_id, "span": _span_payload(anchor.span)} for anchor in document.block_anchors
        ],
        "inline_refs": [_inline_payload(ref) for ref in document.inline_refs],
        "coverage": {
            "regions": [
                {"kind": region.kind, "span": _span_payload(region.span)} for region in document.coverage.regions
            ],
            "exempt_spans": [_span_payload(span) for span in document.coverage.exempt_spans],
            "unmapped_spans": [_span_payload(span) for span in document.coverage.unmapped_spans],
            "total_bytes": document.coverage.total_bytes,
            "covered_bytes": document.coverage.covered_bytes,
        },
        "diagnostics": [diagnostic.to_payload() for diagnostic in document.diagnostics],
        "limit_reached": document.limit_reached,
    }


def build_markdown_document(
    *,
    raw: bytes,
    frontmatter: Frontmatter,
    blocks: tuple[MarkdownBlock, ...],
    headings: tuple[HeadingRecord, ...],
    block_anchors: tuple[BlockAnchor, ...],
    inline_refs: tuple[InlineRef, ...],
    coverage: CoverageReport,
    diagnostics: tuple[Diagnostic, ...],
    limit_reached: bool,
    parser_version: str = OBSIDIAN_PARSER_VERSION,
) -> MarkdownDocument:
    for block in blocks:
        expected = ContentHash(hashlib.sha256(raw[block.span.start_byte : block.span.end_byte]).hexdigest())
        if block.content_hash != expected:
            raise ValueError("block content hash does not match its source slice")
    return MarkdownDocument(
        schema_version=MARKDOWN_IR_SCHEMA_VERSION,
        parser_version=parser_version,
        raw_hash=ContentHash.of_bytes(raw),
        raw_size=len(raw),
        newline_style=detect_newline_style(raw),
        frontmatter=frontmatter,
        blocks=blocks,
        headings=headings,
        block_anchors=block_anchors,
        inline_refs=inline_refs,
        coverage=coverage,
        diagnostics=diagnostics,
        limit_reached=limit_reached,
    )


def build_raw_document(raw: bytes, path: VaultRelativePath | None = None) -> MarkdownDocument:
    """Wrap bytes as one opaque raw block without applying Markdown semantics."""

    del path
    if not raw:
        return MarkdownDocument(
            schema_version=MARKDOWN_IR_SCHEMA_VERSION,
            parser_version=OBSIDIAN_PARSER_VERSION,
            raw_hash=ContentHash.of_bytes(raw),
            raw_size=0,
            newline_style="none",
            frontmatter=Frontmatter("absent", None, None, 0, (), None),
            blocks=(),
            headings=(),
            block_anchors=(),
            inline_refs=(),
            coverage=CoverageReport((), (), (), 0, 0),
            diagnostics=(),
            limit_reached=False,
        )
    lines = LineIndex(raw)
    span = lines.span(0, len(raw))
    block = MarkdownBlock("raw", span, ContentHash.of_bytes(raw), 0)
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


def _span_from_payload(payload: object) -> SourceSpan:
    if not isinstance(payload, dict) or not all(
        isinstance(payload.get(key), int)
        for key in ("start_byte", "end_byte", "start_line", "end_line", "start_column", "end_column")
    ):
        raise ValueError("malformed source span payload")
    return SourceSpan(
        int(payload["start_byte"]),
        int(payload["end_byte"]),
        int(payload["start_line"]),
        int(payload["end_line"]),
        int(payload["start_column"]),
        int(payload["end_column"]),
    )


def _inline_from_payload(payload: object) -> InlineRef:
    if not isinstance(payload, dict):
        raise ValueError("malformed inline reference")
    wikilink_payload = payload.get("wikilink")
    markdown_payload = payload.get("markdown_link")
    wikilink = None
    if isinstance(wikilink_payload, dict):
        wikilink = WikilinkTarget(
            str(wikilink_payload.get("path", "")),
            str(wikilink_payload["heading"]) if wikilink_payload.get("heading") is not None else None,
            str(wikilink_payload["block_id"]) if wikilink_payload.get("block_id") is not None else None,
            str(wikilink_payload["alias"]) if wikilink_payload.get("alias") is not None else None,
        )
    markdown_link = None
    if isinstance(markdown_payload, dict):
        markdown_link = MarkdownLinkTarget(
            str(markdown_payload.get("text", "")),
            str(markdown_payload.get("destination", "")),
            str(markdown_payload["title"]) if markdown_payload.get("title") is not None else None,
            bool(markdown_payload.get("is_image", False)),
        )
    return InlineRef(
        payload["kind"],
        _span_from_payload(payload["span"]),
        wikilink=wikilink,
        markdown_link=markdown_link,
        citation_key=str(payload["citation_key"]) if payload.get("citation_key") is not None else None,
        citation_locator=str(payload["citation_locator"]) if payload.get("citation_locator") is not None else None,
        footnote_label=str(payload["footnote_label"]) if payload.get("footnote_label") is not None else None,
    )


def document_from_payload(payload: object) -> MarkdownDocument:
    """Strict decoder for the path-independent parse-metadata cache."""

    if not isinstance(payload, dict):
        raise ValueError("malformed document payload")
    if payload.get("schema_version") != MARKDOWN_IR_SCHEMA_VERSION:
        raise ValueError("unsupported Markdown IR schema version")
    from knot_base.domain.diagnostics import Diagnostic
    from knot_base.domain.identity import VaultRelativePath

    frontmatter_payload = payload["frontmatter"]
    if not isinstance(frontmatter_payload, dict):
        raise ValueError("malformed frontmatter payload")
    entries = tuple(
        FrontmatterEntry(
            key=str(item["key"]),
            kind=item["kind"],
            span=_span_from_payload(item["span"]),
            scalar=str(item["scalar"]) if item.get("scalar") is not None else None,
            items=tuple(str(value) for value in item.get("items", [])),
            mapping_keys=tuple(str(value) for value in item.get("mapping_keys", [])),
            value_span=_span_from_payload(item["value_span"]) if item.get("value_span") is not None else None,
            quoted=bool(item.get("quoted", False)),
            key_span=_span_from_payload(item["key_span"]) if item.get("key_span") is not None else None,
        )
        for item in frontmatter_payload["entries"]
    )
    frontmatter = Frontmatter(
        frontmatter_payload["status"],
        _span_from_payload(frontmatter_payload["span"]) if frontmatter_payload.get("span") is not None else None,
        ContentHash(str(frontmatter_payload["raw_hash"])) if frontmatter_payload.get("raw_hash") is not None else None,
        int(frontmatter_payload["body_start"]),
        entries,
        str(frontmatter_payload["id_value"]) if frontmatter_payload.get("id_value") is not None else None,
    )
    blocks = tuple(
        MarkdownBlock(
            kind=item["kind"],
            span=_span_from_payload(item["span"]),
            content_hash=ContentHash(str(item["content_hash"])),
            ordinal=int(item["ordinal"]),
            level=int(item["level"]) if item.get("level") is not None else None,
            heading_text=str(item["heading_text"]) if item.get("heading_text") is not None else None,
            anchor=str(item["anchor"]) if item.get("anchor") is not None else None,
            block_id=str(item["block_id"]) if item.get("block_id") is not None else None,
            fence_info=str(item["fence_info"]) if item.get("fence_info") is not None else None,
            table_alignments=tuple(item.get("table_alignments", [])),
            callout_type=str(item["callout_type"]) if item.get("callout_type") is not None else None,
            inline_refs=tuple(_inline_from_payload(ref) for ref in item.get("inline_refs", [])),
        )
        for item in payload["blocks"]
    )
    headings = tuple(
        HeadingRecord(
            int(item["level"]),
            str(item["text"]),
            str(item["anchor"]),
            _span_from_payload(item["span"]),
            bool(item["setext"]),
            str(item["block_id"]) if item.get("block_id") is not None else None,
        )
        for item in payload["headings"]
    )
    anchors = tuple(
        BlockAnchor(str(item["block_id"]), _span_from_payload(item["span"])) for item in payload["block_anchors"]
    )
    refs = tuple(_inline_from_payload(item) for item in payload["inline_refs"])
    coverage_payload = payload["coverage"]
    if not isinstance(coverage_payload, dict):
        raise ValueError("malformed coverage payload")
    coverage = CoverageReport(
        regions=tuple(
            CoverageRegion(item["kind"], _span_from_payload(item["span"])) for item in coverage_payload["regions"]
        ),
        exempt_spans=tuple(_span_from_payload(item) for item in coverage_payload["exempt_spans"]),
        unmapped_spans=tuple(_span_from_payload(item) for item in coverage_payload["unmapped_spans"]),
        total_bytes=int(coverage_payload["total_bytes"]),
        covered_bytes=int(coverage_payload["covered_bytes"]),
    )
    diagnostics = tuple(
        Diagnostic(
            item["code"],
            item.get("severity", "warning"),
            VaultRelativePath(str(item["path"])) if item.get("path") is not None else None,
            _span_from_payload(
                {
                    "start_byte": item.get("start_byte", -1),
                    "end_byte": item.get("end_byte", -1),
                    "start_line": item.get("start_line", 1),
                    "end_line": item.get("end_line", 1),
                    "start_column": item.get("start_column", 0),
                    "end_column": item.get("end_column", 0),
                }
            )
            if item.get("start_byte") is not None and item.get("end_byte") is not None
            else None,
            str(item["subject_ref"]) if item.get("subject_ref") is not None else None,
        )
        for item in payload.get("diagnostics", [])
    )
    return MarkdownDocument(
        schema_version=int(payload["schema_version"]),
        parser_version=str(payload["parser_version"]),
        raw_hash=ContentHash(str(payload["raw_hash"])),
        raw_size=int(payload["raw_size"]),
        newline_style=payload["newline_style"],
        frontmatter=frontmatter,
        blocks=blocks,
        headings=headings,
        block_anchors=anchors,
        inline_refs=refs,
        coverage=coverage,
        diagnostics=diagnostics,
        limit_reached=bool(payload.get("limit_reached", False)),
    )
