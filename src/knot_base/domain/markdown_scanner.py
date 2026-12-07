"""Deterministic Obsidian block scanner over raw bytes.

The scanner partitions the body into contiguous, non-overlapping blocks, keeps every rich
construct intact and never normalizes source text. Inline references are added by the
next stage.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from knot_base.domain.diagnostics import Diagnostic, DiagnosticBag
from knot_base.domain.identity import ContentHash
from knot_base.domain.limits import MAX_BLOCKS_PER_NOTE
from knot_base.domain.markdown import (
    BlockAnchor,
    HeadingRecord,
    IrBlockKind,
    LineIndex,
    MarkdownBlock,
    TableAlignment,
)
from knot_base.domain.structure import SourceSpan

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?)|[ \t]*)$")
_SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_LIST = re.compile(r"^ {0,3}([-+*]|\d{1,9}[.)])[ \t]+")
_QUOTE = re.compile(r"^ {0,3}>[ \t]?(.*)$")
_FOOTNOTE = re.compile(r"^ {0,3}\[\^([^\]]+)\]:")
_THEMATIC = re.compile(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
_DELIMITER_CELL = re.compile(r"^:?-{3,}:?$")
_BLOCK_ID = re.compile(r"(?:^|[ \t])\^([A-Za-z0-9-]{1,64})[ \t]*$")
_EMBED_ONLY = re.compile(r"^!\[\[([^\]]+)\]\]$")
_IMAGE_ONLY = re.compile(r"^!\[[^\]]*\]\([^)]*\)$")
_CALLOUT = re.compile(r"^\[!([A-Za-z]+)\](?:[ \t]+(.*))?$")
CALLOUT_TYPES = frozenset(
    {"note", "tip", "info", "warning", "success", "question", "failure", "danger", "bug", "example", "quote"}
)
IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".avif"})


@dataclass(frozen=True, slots=True)
class _Line:
    start: int
    end: int
    text: str | None


@dataclass(frozen=True, slots=True)
class BlockScanResult:
    blocks: tuple[MarkdownBlock, ...]
    headings: tuple[HeadingRecord, ...]
    block_anchors: tuple[BlockAnchor, ...]
    diagnostics: tuple[Diagnostic, ...]
    limit_reached: bool


def _lines(raw: bytes, body_start: int) -> list[_Line]:
    lines: list[_Line] = []
    position = body_start
    while position < len(raw):
        newline = position
        while newline < len(raw) and raw[newline] not in (10, 13):
            newline += 1
        end = newline
        if end < len(raw):
            if raw[end] == 13 and end + 1 < len(raw) and raw[end + 1] == 10:
                end += 2
            else:
                end += 1
        try:
            text: str | None = raw[position:newline].decode("utf-8")
        except UnicodeDecodeError:
            text = None
        lines.append(_Line(position, end, text))
        position = end
    return lines


def _is_blank(line: _Line) -> bool:
    return line.text is not None and not line.text.strip()


def _indent(text: str) -> int:
    return len(text) - len(text.lstrip(" \t"))


def _split_row(text: str) -> tuple[str, ...]:
    cells: list[str] = []
    current: list[str] = []
    escaped = False
    backtick = False
    for char in text.strip().strip("|"):
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == "\\":
            current.append(char)
            escaped = True
            continue
        if char == "`":
            backtick = not backtick
            current.append(char)
            continue
        if char == "|" and not backtick:
            cells.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    cells.append("".join(current).strip())
    return tuple(cells)


def _alignment(cell: str) -> TableAlignment | None:
    stripped = cell.strip()
    if not _DELIMITER_CELL.match(stripped):
        return None
    left = stripped.startswith(":")
    right = stripped.endswith(":")
    if left and right:
        return "center"
    if left:
        return "left"
    if right:
        return "right"
    return "none"


def _table_alignments(line: _Line) -> tuple[TableAlignment, ...] | None:
    if line.text is None or "|" not in line.text:
        return None
    cells = _split_row(line.text)
    if not cells or not all(_alignment(cell) is not None for cell in cells):
        return None
    return tuple(_alignment(cell) or "none" for cell in cells)


def _heading_text(raw_text: str) -> tuple[str, str | None]:
    text = raw_text.strip()
    block_id: str | None = None
    match = _BLOCK_ID.search(text)
    if match is not None:
        block_id = match.group(1)
        text = text[: match.start()].rstrip()
    text = re.sub(r"[ \t]+#+[ \t]*$", "", text).strip()
    return text, block_id


def _slug(text: str) -> str:
    cleaned = re.sub(r"[`*_~\[\]()#>!]", "", text).strip().lower()
    cleaned = re.sub(r"[^\w\s-]", "", cleaned, flags=re.UNICODE)
    cleaned = re.sub(r"[\s_-]+", "-", cleaned).strip("-")
    return cleaned or "section"


def _block_id_at_end(text: str) -> str | None:
    match = _BLOCK_ID.search(text)
    return match.group(1) if match is not None else None


def _is_starter(line: _Line) -> bool:
    text = line.text
    if text is None:
        return False
    stripped = text.strip()
    if not stripped:
        return False
    if _FENCE.match(text) or _ATX.match(text):
        return True
    if stripped.startswith("$$") or stripped.startswith(">") or stripped.startswith("<!--"):
        return True
    if _LIST.match(text) or _FOOTNOTE.match(text) or _THEMATIC.match(text):
        return True
    if _indent(text) >= 4:
        return True
    return bool(_IMAGE_ONLY.match(stripped) or _EMBED_ONLY.match(stripped))


def scan_blocks(raw: bytes, body_start: int) -> BlockScanResult:
    if not isinstance(raw, bytes):
        raise ValueError("block scanner requires bytes")
    if body_start < 0 or body_start > len(raw):
        raise ValueError("body start is outside the document")
    if body_start == len(raw):
        return BlockScanResult((), (), (), (), False)

    lines = _lines(raw, body_start)
    bag = DiagnosticBag()
    blocks: list[MarkdownBlock] = []
    headings: list[HeadingRecord] = []
    anchors: list[BlockAnchor] = []
    anchor_ids: set[str] = set()
    heading_occurrences: dict[str, int] = {}
    limit_reached = False
    index = 0

    while index < len(lines):
        pending_start = lines[index].start if index < len(lines) else len(raw)
        while index < len(lines) and _is_blank(lines[index]):
            index += 1
        if index >= len(lines):
            span = _span(raw, pending_start, len(raw))
            blocks.append(_block(raw, "raw", span, len(blocks)))
            break
        if len(blocks) >= MAX_BLOCKS_PER_NOTE - 1:
            span = _span(raw, pending_start, len(raw))
            blocks.append(_block(raw, "raw", span, len(blocks)))
            bag.add(Diagnostic("parse_limit_reached", "warning"))
            limit_reached = True
            break

        line = lines[index]
        if line.text is None:
            end = line.end
            index += 1
            while index < len(lines) and lines[index].text is None:
                end = lines[index].end
                index += 1
            blocks.append(_block(raw, "raw", _span(raw, pending_start, end), len(blocks)))
            bag.add(Diagnostic("invalid_utf8_content", "warning", span=_span(raw, line.start, line.end)))
            continue

        text = line.text
        stripped = text.strip()
        consumed = index + 1
        kind: IrBlockKind = "paragraph"
        level: int | None = None
        heading_text: str | None = None
        anchor: str | None = None
        block_id: str | None = None
        fence_info: str | None = None
        table_alignments: tuple[TableAlignment, ...] = ()
        callout_type: str | None = None

        fence = _FENCE.match(text)
        if fence is not None:
            marker = fence.group(1)
            char = marker[0]
            minimum = len(marker)
            info = fence.group(2).strip()
            info_token = info.split()[0].lower() if info else ""
            fence_info = info or None
            if info_token == "mermaid":
                kind = "diagram"
            elif info_token in {"math", "latex", "tex"}:
                kind = "formula"
            else:
                kind = "code"
            consumed = index + 1
            closed = False
            while consumed < len(lines):
                candidate_text = lines[consumed].text
                consumed += 1
                if candidate_text is None:
                    continue
                closing = re.match(rf"^ {{0,3}}{re.escape(char)}{{{minimum},}}[ \t]*$", candidate_text)
                if closing is not None:
                    closed = True
                    break
            if not closed:
                bag.add(Diagnostic("unclosed_fence", "warning", span=_span(raw, line.start, lines[-1].end)))
        elif stripped.startswith("$$"):
            kind = "formula"
            if len(stripped) > 4 and stripped.endswith("$$"):
                consumed = index + 1
            else:
                consumed = index + 1
                closed = False
                while consumed < len(lines):
                    candidate_text = lines[consumed].text
                    consumed += 1
                    if candidate_text is not None and candidate_text.strip() == "$$":
                        closed = True
                        break
                if not closed:
                    bag.add(Diagnostic("unclosed_math", "warning", span=_span(raw, line.start, lines[-1].end)))
        elif _indent(text) >= 4:
            kind = "code"
            consumed = index + 1
            while consumed < len(lines) and (_is_blank(lines[consumed]) or _indent(lines[consumed].text or "") >= 4):
                consumed += 1
        elif (atx := _ATX.match(text)) is not None:
            kind = "heading"
            level = len(atx.group(1))
            heading_text, block_id = _heading_text(atx.group(2) or "")
        elif (
            index + 1 < len(lines)
            and lines[index + 1].text is not None
            and _SETEXT.match(lines[index + 1].text or "") is not None
        ):
            kind = "heading"
            underline = (_SETEXT.match(lines[index + 1].text or "")).group(1)  # type: ignore[union-attr]
            level = 1 if underline.startswith("=") else 2
            heading_text, block_id = _heading_text(text)
            consumed = index + 2
        elif index + 1 < len(lines) and _table_alignments(lines[index + 1]) is not None and "|" in text:
            kind = "table"
            table_alignments = _table_alignments(lines[index + 1]) or ("none",)
            consumed = index + 2
            while consumed < len(lines):
                candidate_line = lines[consumed]
                if candidate_line.text is None or not candidate_line.text.strip() or "|" not in candidate_line.text:
                    break
                consumed += 1
        elif stripped.startswith(">"):
            consumed = index + 1
            while consumed < len(lines):
                candidate_line = lines[consumed]
                if candidate_line.text is None:
                    break
                if candidate_line.text.lstrip().startswith(">"):
                    consumed += 1
                    continue
                if candidate_line.text.strip() and _indent(candidate_line.text) >= 2:
                    consumed += 1
                    continue
                break
            first_content = (_QUOTE.match(text).group(1) if _QUOTE.match(text) else "").strip()  # type: ignore[union-attr]
            callout = _CALLOUT.match(first_content)
            if callout is not None and callout.group(1).lower() in CALLOUT_TYPES:
                kind = "callout"
                callout_type = callout.group(1).lower()
            else:
                kind = "quote"
        elif _LIST.match(text) is not None:
            kind = "list"
            marker_indent = _indent(text)
            consumed = index + 1
            while consumed < len(lines):
                candidate_line = lines[consumed]
                if candidate_line.text is None:
                    break
                candidate_text = candidate_line.text
                if not candidate_text.strip():
                    if consumed + 1 < len(lines) and (
                        _indent(lines[consumed + 1].text or "") > marker_indent
                        or _LIST.match(lines[consumed + 1].text or "") is not None
                    ):
                        consumed += 1
                        continue
                    break
                if _LIST.match(candidate_text) is not None or _indent(candidate_text) > marker_indent:
                    consumed += 1
                    continue
                break
        elif stripped.startswith("<!--"):
            kind = "html_comment"
            consumed = index + 1
            closed = "-->" in stripped
            while not closed and consumed < len(lines):
                candidate_text = lines[consumed].text
                consumed += 1
                if candidate_text is not None and "-->" in candidate_text:
                    closed = True
            if not closed:
                bag.add(Diagnostic("unclosed_html_comment", "warning", span=_span(raw, line.start, lines[-1].end)))
        elif _FOOTNOTE.match(text) is not None:
            kind = "footnote"
            consumed = index + 1
            while consumed < len(lines) and (_is_blank(lines[consumed]) or _indent(lines[consumed].text or "") >= 2):
                consumed += 1
        elif _EMBED_ONLY.match(stripped) is not None or _IMAGE_ONLY.match(stripped) is not None:
            kind = "image" if _is_image_embed(stripped) else "attachment"
        elif _THEMATIC.match(text) is not None:
            kind = "thematic_break"
        else:
            kind = "paragraph"
            consumed = index + 1
            while consumed < len(lines):
                candidate_line = lines[consumed]
                if _is_blank(candidate_line) or _is_starter(candidate_line):
                    break
                consumed += 1

        end = lines[consumed - 1].end
        span = _span(raw, pending_start, end)
        # A block id may terminate any non-code block; keep the source text untouched.
        if kind not in {"code", "diagram", "formula", "html_comment"}:
            last_text = lines[consumed - 1].text or ""
            found_id = block_id or _block_id_at_end(last_text)
            if found_id is not None:
                block_id = found_id
                anchor_span = _find_block_id_span(raw, lines[consumed - 1], found_id)
                if found_id in anchor_ids:
                    bag.add(Diagnostic("duplicate_block_id", "warning", path=None, span=anchor_span))
                else:
                    anchor_ids.add(found_id)
                anchors.append(BlockAnchor(found_id, anchor_span))

        if kind == "heading":
            raw_heading = heading_text or ""
            if not raw_heading.strip():
                bag.add(Diagnostic("empty_heading_text", "warning", span=span))
            base_anchor = _slug(raw_heading)
            occurrence = heading_occurrences.get(base_anchor, 0)
            heading_occurrences[base_anchor] = occurrence + 1
            anchor = base_anchor if occurrence == 0 else f"{base_anchor}-{occurrence}"
            if occurrence:
                bag.add(Diagnostic("duplicate_heading", "warning", span=span, subject_ref=base_anchor))
            headings.append(
                HeadingRecord(
                    level=level or 1,
                    text=raw_heading,
                    anchor=anchor,
                    span=span,
                    setext=consumed > index + 1 and _ATX.match(text) is None,
                    block_id=block_id,
                )
            )

        block = MarkdownBlock(
            kind=kind,
            span=span,
            content_hash=ContentHash.of_bytes(raw[span.start_byte : span.end_byte]),
            ordinal=len(blocks),
            level=level,
            heading_text=heading_text,
            anchor=anchor,
            block_id=block_id,
            fence_info=fence_info,
            table_alignments=table_alignments,
            callout_type=callout_type,
        )
        blocks.append(block)
        index = consumed

    return BlockScanResult(
        blocks=tuple(blocks),
        headings=tuple(headings),
        block_anchors=tuple(anchors),
        diagnostics=bag.items(),
        limit_reached=limit_reached or bag.truncated,
    )


def _span(raw: bytes, start: int, end: int) -> SourceSpan:
    return LineIndex(raw).span(start, end)


def _block(raw: bytes, kind: IrBlockKind, span: SourceSpan, ordinal: int) -> MarkdownBlock:
    return MarkdownBlock(kind, span, ContentHash.of_bytes(raw[span.start_byte : span.end_byte]), ordinal)


def _is_image_embed(stripped: str) -> bool:
    match = _EMBED_ONLY.match(stripped)
    if match is None:
        return _IMAGE_ONLY.match(stripped) is not None
    target = match.group(1).split("|")[0].split("#")[0]
    dot = target.rfind(".")
    return dot > 0 and target[dot:].lower() in IMAGE_EXTENSIONS


def _find_block_id_span(raw: bytes, line: _Line, block_id: str) -> SourceSpan:
    marker = ("^" + block_id).encode()
    start = raw.rfind(marker, line.start, line.end)
    if start < 0:
        start = line.start
    return LineIndex(raw).span(start, start + len(marker))
