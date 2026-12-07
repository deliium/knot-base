"""Logical segmentation of oversized blocks without breaking protected content."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from knot_base.domain.diagnostics import Diagnostic, DiagnosticBag
from knot_base.domain.identity import ContentHash
from knot_base.domain.limits import MAX_BLOCK_BYTES
from knot_base.domain.markdown import InlineRef, MarkdownBlock
from knot_base.domain.structure import SourceSpan

PROTECTED_KINDS = frozenset(
    {"table", "code", "formula", "image", "diagram", "callout", "attachment", "html_comment", "footnote"}
)
_MIN_SEGMENT = 4 * 1024
_LIST_ITEM = re.compile(r"^(?:[-+*]|\d{1,9}[.)])[ \t]+")


@dataclass(frozen=True, slots=True)
class SegmentationResult:
    blocks: tuple[MarkdownBlock, ...]
    diagnostics: tuple[Diagnostic, ...]
    limit_reached: bool


def _boundaries(raw: bytes, start: int, end: int) -> list[int]:
    points: list[int] = []
    for index in range(start, end):
        byte = raw[index]
        if byte == 13:
            points.append(index + 2 if index + 1 < end and raw[index + 1] == 10 else index + 1)
        elif byte == 10:
            points.append(index + 1)
        elif byte in (46, 33, 63) and index + 1 < end and raw[index + 1] == 32:
            points.append(index + 2)
    return points


def _list_boundaries(raw: bytes, start: int, end: int) -> list[int]:
    points: list[int] = []
    position = start
    while position < end:
        newline = position
        while newline < end and raw[newline] not in (10, 13):
            newline += 1
        line = raw[position:newline].decode("utf-8", errors="replace")
        if _LIST_ITEM.match(line):
            points.append(position)
        if newline >= end:
            break
        position = newline + 2 if raw[newline : newline + 2] == b"\r\n" else newline + 1
    return points


def _safe_point(position: int, refs: tuple[InlineRef, ...]) -> bool:
    return all(not ref.span.start_byte < position < ref.span.end_byte for ref in refs)


def _split_block(raw: bytes, block: MarkdownBlock, points: list[int], ordinal: int) -> tuple[list[MarkdownBlock], bool]:
    ordered = sorted({point for point in points if block.span.start_byte < point < block.span.end_byte})
    ranges: list[tuple[int, int]] = []
    start = block.span.start_byte
    while block.span.end_byte - start > MAX_BLOCK_BYTES:
        limit = start + MAX_BLOCK_BYTES
        candidate: int | None = None
        for point in ordered:
            if point <= start or point > limit:
                continue
            if point - start < _MIN_SEGMENT or block.span.end_byte - point < _MIN_SEGMENT:
                continue
            if not _safe_point(point, block.inline_refs):
                continue
            candidate = point
        if candidate is None:
            break
        ranges.append((start, candidate))
        start = candidate
    if start < block.span.end_byte:
        ranges.append((start, block.span.end_byte))
    if len(ranges) <= 1:
        return [replace(block, ordinal=ordinal)], False
    pieces: list[MarkdownBlock] = []
    for index, (start, end) in enumerate(ranges):
        span = _span(raw, start, end)
        refs = tuple(
            ref
            for ref in block.inline_refs
            if span.start_byte <= ref.span.start_byte and ref.span.end_byte <= span.end_byte
        )
        pieces.append(
            replace(
                block,
                span=span,
                content_hash=ContentHash.of_bytes(raw[start:end]),
                ordinal=ordinal + index,
                inline_refs=refs,
            )
        )
    return pieces, True


def segment_blocks(blocks: tuple[MarkdownBlock, ...], raw: bytes) -> SegmentationResult:
    bag = DiagnosticBag()
    result: list[MarkdownBlock] = []
    limit_reached = False
    for block in blocks:
        length = block.span.byte_length
        if length <= MAX_BLOCK_BYTES:
            result.append(replace(block, ordinal=len(result)))
            continue
        if block.kind in PROTECTED_KINDS:
            bag.add(Diagnostic("protected_block_too_large", "warning", span=block.span))
            limit_reached = True
            result.append(replace(block, ordinal=len(result)))
            continue
        if block.kind == "paragraph":
            points = _boundaries(raw, block.span.start_byte, block.span.end_byte)
            pieces, split = _split_block(raw, block, points, len(result))
            if split:
                bag.add(Diagnostic("oversized_paragraph_split", "info", span=block.span))
            else:
                bag.add(Diagnostic("protected_block_too_large", "warning", span=block.span))
                limit_reached = True
            result.extend(pieces)
            continue
        if block.kind == "list":
            pieces, split = _split_block(
                raw, block, _list_boundaries(raw, block.span.start_byte, block.span.end_byte), len(result)
            )
            if not split:
                bag.add(Diagnostic("protected_block_too_large", "warning", span=block.span))
                limit_reached = True
            result.extend(pieces)
            continue
        bag.add(Diagnostic("protected_block_too_large", "warning", span=block.span))
        limit_reached = True
        result.append(replace(block, ordinal=len(result)))
    return SegmentationResult(tuple(result), bag.items(), limit_reached)


def _span(raw: bytes, start: int, end: int) -> SourceSpan:
    from knot_base.domain.markdown import LineIndex

    return LineIndex(raw).span(start, end)
