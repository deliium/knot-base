"""Inert Markdown, HTML and text importers.

No importer fetches a resource, executes active content or writes the source file.
Unsupported formats return an explicit refusal.
"""

from __future__ import annotations

from html.parser import HTMLParser
from typing import Protocol

from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.identity import ContentHash, VaultRelativePath
from knot_base.domain.markdown import MarkdownDocument, build_raw_document
from knot_base.domain.records import SourceRef
from knot_base.domain.results import Ok, Result, err, ok
from knot_base.domain.sources import (
    SOURCE_IMPORTER_VERSION,
    ImportCoverage,
    ImportedSource,
    ImportMapping,
    validate_source_bytes,
)
from knot_base.domain.structure import SourceSpan

_DROP_CONTENT = frozenset({"script", "style", "iframe", "object", "embed", "noembed", "noframes"})
_VOID = frozenset({"br", "hr", "img", "input", "meta", "link", "base", "area", "col", "source", "track", "wbr"})
_ACTIVE_ATTR_PREFIXES = ("on",)
_HEADINGS = {f"h{level}": level for level in range(1, 7)}


class _Parser(Protocol):
    def parse_document(self, path: VaultRelativePath, raw: bytes) -> Result[MarkdownDocument]: ...


class _Importer(Protocol):
    def import_source(self, ref: SourceRef, raw: bytes) -> Result[ImportedSource]: ...


class _HtmlToMarkdown(HTMLParser):
    def __init__(self, raw: bytes) -> None:
        super().__init__(convert_charrefs=True)
        self.raw = raw
        self.output: list[str] = []
        self.skip_depth = 0
        self.pre = False
        self.lists: list[str] = []
        self.active: list[SourceSpan] = []
        self.counts: dict[str, int] = {}
        self._line_starts = self._compute_line_starts(raw)
        self._link_targets: list[str] = []
        self._in_table_row = False
        self.mapped_input: list[tuple[int, int]] = []
        self.unmapped_input: list[tuple[int, int]] = []
        self._cursor = 0

    @staticmethod
    def _compute_line_starts(raw: bytes) -> list[int]:
        starts = [0]
        index = 0
        while index < len(raw):
            if raw[index] == 10:
                starts.append(index + 1)
            index += 1
        return starts

    def _position(self) -> int:
        line, column = self.getpos()
        if 1 <= line <= len(self._line_starts):
            return min(len(self.raw), self._line_starts[line - 1] + column)
        return 0

    def _count(self, name: str) -> None:
        self.counts[name] = self.counts.get(name, 0) + 1

    def _advance(self) -> None:
        position = self._position()
        if position <= self._cursor:
            return
        if self.skip_depth:
            self.unmapped_input.append((self._cursor, position))
        else:
            self.mapped_input.append((self._cursor, position))
        self._cursor = position

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._advance()
        lowered = tag.lower()
        if lowered in _DROP_CONTENT:
            self.skip_depth += 1
            start = self._position()
            self.active.append(SourceSpan(start, min(len(self.raw), start + 1), 1, 1, 0, 1))
            self._count("active_content")
            return
        if self.skip_depth:
            return
        if any(name.lower().startswith(_ACTIVE_ATTR_PREFIXES) for name, _value in attrs):
            self._count("active_content")
        if lowered in _HEADINGS:
            self.output.append("\n\n" + "#" * _HEADINGS[lowered] + " ")
            self._count("heading")
        elif lowered == "p":
            self.output.append("\n\n")
            self._count("paragraph")
        elif lowered == "br":
            self.output.append("\n")
        elif lowered in {"ul", "ol"}:
            self.lists.append(lowered)
            self.output.append("\n")
            self._count("list")
        elif lowered == "li":
            marker = "1. " if self.lists and self.lists[-1] == "ol" else "- "
            self.output.append("\n" + marker)
            self._count("list_item")
        elif lowered == "blockquote":
            self.output.append("\n\n> ")
            self._count("blockquote")
        elif lowered == "pre":
            self.pre = True
            self.output.append("\n\n```\n")
            self._count("code")
        elif lowered == "code" and not self.pre:
            self.output.append("`")
        elif lowered == "strong":
            self.output.append("**")
        elif lowered == "em":
            self.output.append("*")
        elif lowered == "table":
            self.output.append("\n\n| column |\n| --- |\n")
            self._count("table")
        elif lowered == "tr":
            self.output.append("\n|")
            self._in_table_row = True
            self._count("table_row")
        elif lowered in {"td", "th"}:
            self.output.append(" ")
            self._count("table_cell")
        elif lowered == "hr":
            self.output.append("\n\n---\n")
            self._count("thematic_break")
        elif lowered == "a":
            href = next((value or "" for name, value in attrs if name.lower() == "href"), "")
            self.output.append("[")
            self._link_targets.append(href)
            self._count("link")
        elif lowered == "img":
            alt = next((value or "" for name, value in attrs if name.lower() == "alt"), "")
            src = next((value or "" for name, value in attrs if name.lower() == "src"), "")
            self.output.append(f"![{alt}]({src})")
            self._count("image")
        elif lowered not in _VOID:
            self._count("unsupported")

    def handle_endtag(self, tag: str) -> None:
        self._advance()
        lowered = tag.lower()
        if lowered in _DROP_CONTENT:
            if self.skip_depth:
                self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if lowered in _HEADINGS or lowered == "p" or lowered == "table":
            self.output.append("\n\n")
        elif lowered in {"ul", "ol"}:
            if self.lists:
                self.lists.pop()
            self.output.append("\n")
        elif lowered == "pre":
            self.pre = False
            self.output.append("\n```\n")
        elif lowered == "code" and not self.pre:
            self.output.append("`")
        elif lowered == "strong":
            self.output.append("**")
        elif lowered == "em":
            self.output.append("*")
        elif lowered == "tr":
            self.output.append(" |\n")
            self._in_table_row = False
        elif lowered == "a":
            target = self._link_targets.pop() if self._link_targets else ""
            self.output.append(f"]({target})")
        elif lowered in {"td", "th"}:
            self.output.append(" |")

    def handle_data(self, data: str) -> None:
        self._advance()
        if self.skip_depth:
            return
        self.output.append(data)

    def markdown(self) -> str:
        self._advance()
        if self._cursor < len(self.raw):
            if self.skip_depth:
                self.unmapped_input.append((self._cursor, len(self.raw)))
            else:
                self.mapped_input.append((self._cursor, len(self.raw)))
            self._cursor = len(self.raw)
        text = "".join(self.output)
        return text.strip() + "\n" if text.strip() else ""


def _coverage(
    input_bytes: int,
    converted_bytes: int,
    counts: dict[str, int],
    mappings: tuple[ImportMapping, ...] = (),
    *,
    mapped_spans: tuple[tuple[int, int], ...] | None = None,
    unmapped_spans: tuple[tuple[int, int], ...] = (),
) -> ImportCoverage:
    mapped = mapped_spans
    if mapped is None:
        mapped = ((0, input_bytes),) if input_bytes else ()
    return ImportCoverage(
        input_bytes=input_bytes,
        converted_bytes=converted_bytes,
        mapped_input_spans=tuple(sorted(mapped)),
        unmapped_input_spans=tuple(sorted(unmapped_spans)),
        element_counts=tuple(sorted(counts.items())),
        mappings=mappings,
    )


class MarkdownImporter:
    def __init__(self, parser: _Parser) -> None:
        self._parser = parser

    def import_source(self, ref: SourceRef, raw: bytes) -> Result[ImportedSource]:
        if ref.content_hash != ContentHash.of_bytes(raw):
            return err("IO_FAILURE")
        media_type = ref.media_type
        validated = validate_source_bytes(raw, media_type)
        if not isinstance(validated, Ok):
            return validated
        parsed = self._parser.parse_document(VaultRelativePath("source.md"), raw)
        if not isinstance(parsed, Ok):
            return parsed
        document: MarkdownDocument = parsed.value
        mappings = tuple(
            ImportMapping(
                block.span.start_byte, block.span.end_byte, block.span.start_byte, block.span.end_byte, block.ordinal
            )
            for block in document.blocks
        )
        coverage = _coverage(len(raw), len(raw), {"text": len(document.blocks)}, mappings)
        return ok(ImportedSource(ref, document, coverage, document.diagnostics))


class TextImporter:
    def import_source(self, ref: SourceRef, raw: bytes) -> Result[ImportedSource]:
        if ref.content_hash != ContentHash.of_bytes(raw):
            return err("IO_FAILURE")
        media_type = ref.media_type
        validated = validate_source_bytes(raw, media_type)
        if not isinstance(validated, Ok):
            return validated
        document = build_raw_document(raw)
        mappings = (ImportMapping(0, len(raw), 0, len(raw), 0),) if raw else ()
        coverage = _coverage(len(raw), len(raw), {"text": 1 if raw else 0}, mappings)
        return ok(ImportedSource(ref, document, coverage, ()))


class HtmlImporter:
    def __init__(self, parser: _Parser) -> None:
        self._parser = parser

    def import_source(self, ref: SourceRef, raw: bytes) -> Result[ImportedSource]:
        if ref.content_hash != ContentHash.of_bytes(raw):
            return err("IO_FAILURE")
        media_type = ref.media_type
        validated = validate_source_bytes(raw, media_type)
        if not isinstance(validated, Ok):
            return validated
        converter = _HtmlToMarkdown(raw)
        try:
            converter.feed(raw.decode("utf-8"))
        except (UnicodeDecodeError, AssertionError):
            return err("INVALID_ARGUMENT")
        markdown = converter.markdown().encode("utf-8")
        parsed = self._parser.parse_document(VaultRelativePath("source.md"), markdown)
        if not isinstance(parsed, Ok):
            return parsed
        document: MarkdownDocument = parsed.value
        diagnostics = list(document.diagnostics)
        for span in converter.active:
            diagnostics.append(Diagnostic("active_content_dropped", "warning", span=span))
        mappings = tuple(ImportMapping(start, end, 0, len(markdown), None) for start, end in converter.mapped_input)
        coverage = _coverage(
            len(raw),
            len(markdown),
            converter.counts,
            mappings,
            mapped_spans=tuple(converter.mapped_input),
            unmapped_spans=tuple(converter.unmapped_input),
        )
        return ok(ImportedSource(ref, document, coverage, tuple(diagnostics)))


class UnsupportedDocumentImporter:
    def __init__(self, detail_code: str) -> None:
        self._detail_code = detail_code

    def import_source(self, ref: SourceRef, raw: bytes) -> Result[ImportedSource]:
        del ref, raw
        return err("UNAVAILABLE")


class ImporterRegistry:
    def __init__(self, importers: dict[str, _Importer], parser: _Parser) -> None:
        self._importers = dict(importers)
        self._parser = parser
        self._unsupported = UnsupportedDocumentImporter("unqualified_binary_format")

    def import_source(self, ref: SourceRef, raw: bytes) -> Result[ImportedSource]:
        importer = self._importers.get(ref.media_type, self._unsupported)
        return importer.import_source(ref, raw)


def default_registry(parser: _Parser) -> ImporterRegistry:
    return ImporterRegistry(
        {
            "text/markdown": MarkdownImporter(parser),
            "text/html": HtmlImporter(parser),
            "text/plain": TextImporter(),
        },
        parser,
    )


def importer_version() -> str:
    return SOURCE_IMPORTER_VERSION
