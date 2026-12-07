"""Bounded, non-resolving YAML-subset frontmatter scanner.

The parser classifies common Obsidian properties and records exact byte spans. It never
resolves anchors, aliases, tags or merge keys, never re-serializes YAML and never executes
anything. Unsupported constructs preserve the raw region and stop property extraction.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from knot_base.domain.diagnostics import Diagnostic
from knot_base.domain.identity import ContentHash
from knot_base.domain.limits import MAX_FRONTMATTER_BYTES
from knot_base.domain.markdown import (
    Frontmatter,
    FrontmatterEntry,
    LineIndex,
)

BOM = b"\xef\xbb\xbf"
_OPEN = b"---"
_CLOSERS = {b"---", b"..."}
_KEY_LINE = re.compile(r"^([^\s:#][^:]*?)\s*:(.*)$")
_INDENTED = re.compile(r"^[ \t]+")
_SEQUENCE_ITEM = re.compile(r"^[ \t]*-[ \t]+(.*)$")
_MAPPING_KEY = re.compile(r"^[ \t]+([^\s:#][^:]*?)\s*:(.*)$")
_UNSUPPORTED_PREFIXES = ("&", "*", "!", "%")
_NULLS = {"", "null", "Null", "NULL", "~"}


@dataclass(frozen=True, slots=True)
class FrontmatterParseResult:
    frontmatter: Frontmatter
    body_start: int
    diagnostics: tuple[Diagnostic, ...]


@dataclass(frozen=True, slots=True)
class _Line:
    start: int
    end: int
    text: bytes


def _lines(raw: bytes, start: int, end: int) -> list[_Line]:
    result: list[_Line] = []
    position = start
    while position < end:
        newline = position
        while newline < end and raw[newline] not in (10, 13):
            newline += 1
        line_end = newline
        if line_end < end:
            if raw[line_end] == 13 and line_end + 1 < end and raw[line_end + 1] == 10:
                line_end += 2
            else:
                line_end += 1
        result.append(_Line(position, line_end, raw[position:newline]))
        position = line_end
    if position == end and (not result or result[-1].end != end):
        result.append(_Line(end, end, b""))
    return result


def _decode_quoted(value: str) -> tuple[str, bool]:
    if len(value) >= 2 and value[0] == "'" and value[-1] == "'":
        return "'".join(value[1:-1].split("''")), True
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        body = value[1:-1]
        pieces: list[str] = []
        index = 0
        while index < len(body):
            char = body[index]
            if char != "\\":
                pieces.append(char)
                index += 1
                continue
            if index + 1 >= len(body):
                raise ValueError("dangling escape")
            escape = body[index + 1]
            mapping = {"\\": "\\", '"': '"', "n": "\n", "r": "\r", "t": "\t"}
            if escape in mapping:
                pieces.append(mapping[escape])
                index += 2
            elif escape == "u" and index + 5 < len(body) + 1:
                pieces.append(chr(int(body[index + 2 : index + 6], 16)))
                index += 6
            elif escape == "x" and index + 3 < len(body) + 1:
                pieces.append(chr(int(body[index + 2 : index + 4], 16)))
                index += 4
            else:
                raise ValueError("unsupported escape")
        return "".join(pieces), True
    return value, False


def _strip_inline_comment(value: str) -> str:
    quote: str | None = None
    index = 0
    while index < len(value):
        char = value[index]
        if quote is not None:
            if char == quote:
                if quote == "'" and index + 1 < len(value) and value[index + 1] == "'":
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
        elif char == "#" and (index == 0 or value[index - 1] in " \t"):
            return value[:index].rstrip()
        index += 1
    return value.strip()


def _flow_items(value: str) -> tuple[str, ...]:
    body = value.strip()
    if not (body.startswith("[") and body.endswith("]")):
        raise ValueError("not a flow sequence")
    inner = body[1:-1]
    items: list[str] = []
    current: list[str] = []
    quote: str | None = None
    for char in inner:
        if quote is not None:
            current.append(char)
            if char == quote:
                quote = None
            continue
        if char in {"'", '"'}:
            quote = char
            current.append(char)
        elif char in "{}":
            raise ValueError("nested flow maps are unsupported")
        elif char == ",":
            items.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if quote is not None:
        raise ValueError("unterminated flow scalar")
    tail = "".join(current).strip()
    if tail:
        items.append(tail)
    decoded: list[str] = []
    for item in items:
        scalar, _quoted = _decode_quoted(item)
        decoded.append(scalar)
    return tuple(decoded)


def _classify_value(value: str) -> tuple[str, str | None]:
    stripped = _strip_inline_comment(value)
    if not stripped:
        return "null", None
    if stripped in _NULLS:
        return "null", None
    if stripped[0] in _UNSUPPORTED_PREFIXES:
        raise ValueError("active or unsupported YAML construct")
    if stripped.startswith("["):
        return "sequence", None
    if stripped.startswith("{"):
        raise ValueError("flow maps are unsupported")
    if stripped[0] in {"'", '"'}:
        scalar, _quoted = _decode_quoted(stripped)
        return "scalar", scalar
    return "scalar", stripped


def parse_frontmatter(raw: bytes) -> FrontmatterParseResult:
    diagnostics: list[Diagnostic] = []
    if not isinstance(raw, bytes):
        raise ValueError("frontmatter parser requires bytes")

    bom = BOM if raw.startswith(BOM) else b""
    first_start = len(bom)
    first_end = first_start
    while first_end < len(raw) and raw[first_end] not in (10, 13):
        first_end += 1
    first_text = raw[first_start:first_end]
    if first_text != _OPEN:
        return FrontmatterParseResult(
            Frontmatter("absent", None, None, 0, (), None),
            0,
            tuple(diagnostics),
        )

    lines = _lines(raw, len(bom), len(raw))
    close_line: _Line | None = None
    for line in lines[1:]:
        if line.text in _CLOSERS:
            close_line = line
            break

    if close_line is None:
        span = LineIndex(raw).span(0, len(raw)) if raw else None
        diagnostics.append(Diagnostic("frontmatter_unparseable", "warning", subject_ref="no_closing_delimiter"))
        return FrontmatterParseResult(
            Frontmatter(
                "unparseable",
                span,
                ContentHash.of_bytes(raw),
                len(raw),
                (),
                None,
                insertion_offset=None,
            ),
            len(raw),
            tuple(diagnostics),
        )

    region_end = close_line.end
    span = LineIndex(raw).span(0, region_end)
    raw_hash = ContentHash(hashlib.sha256(raw[0:region_end]).hexdigest())
    insertion_offset = close_line.start

    if region_end > MAX_FRONTMATTER_BYTES:
        diagnostics.append(Diagnostic("frontmatter_unparseable", "warning", subject_ref="too_large"))
        return FrontmatterParseResult(
            Frontmatter("too_large", span, raw_hash, region_end, (), None, insertion_offset=insertion_offset),
            region_end,
            tuple(diagnostics),
        )

    content = lines[1:]
    if close_line in content:
        content = content[: content.index(close_line)]
    try:
        entries, id_value, fatal = _parse_entries(raw, content, diagnostics)
    except (ValueError, UnicodeDecodeError, IndexError):
        diagnostics.append(Diagnostic("frontmatter_unparseable", "warning", subject_ref="malformed"))
        return FrontmatterParseResult(
            Frontmatter("unparseable", span, raw_hash, region_end, (), None, insertion_offset=insertion_offset),
            region_end,
            tuple(diagnostics),
        )

    status: str = "unparseable" if fatal else "parsed"
    return FrontmatterParseResult(
        Frontmatter(
            status,  # type: ignore[arg-type]
            span,
            raw_hash,
            region_end,
            tuple(entries),
            id_value if status == "parsed" else None,
            insertion_offset=insertion_offset,
        ),
        region_end,
        tuple(diagnostics),
    )


def _parse_entries(
    raw: bytes,
    lines: list[_Line],
    diagnostics: list[Diagnostic],
) -> tuple[list[FrontmatterEntry], str | None, bool]:
    entries: list[FrontmatterEntry] = []
    seen: set[str] = set()
    id_value: str | None = None
    fatal = False
    index = 0
    while index < len(lines):
        line = lines[index]
        text = line.text.decode("utf-8")
        stripped = text.strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        if _INDENTED.match(text):
            diagnostics.append(Diagnostic("frontmatter_unparseable", "warning", subject_ref="orphan_indent"))
            fatal = True
            index += 1
            continue

        match = _KEY_LINE.match(text)
        if match is None:
            diagnostics.append(Diagnostic("frontmatter_unparseable", "warning", subject_ref="not_a_mapping"))
            fatal = True
            index += 1
            continue
        key = match.group(1).strip()
        value_text = match.group(2)
        if key in seen:
            diagnostics.append(Diagnostic("frontmatter_duplicate_key", "warning", subject_ref=key))
            if key == "id":
                fatal = True
        seen.add(key)
        if key.startswith("?") or key == "<<":
            diagnostics.append(Diagnostic("frontmatter_unsupported_construct", "warning", subject_ref=key))
            fatal = True

        continuation_end = index + 1
        while continuation_end < len(lines):
            candidate = lines[continuation_end]
            candidate_text = candidate.text.decode("utf-8")
            if not candidate_text.strip():
                continuation_end += 1
                continue
            if _INDENTED.match(candidate_text):
                continuation_end += 1
                continue
            break

        continuation = lines[index + 1 : continuation_end]
        entry_end = continuation[-1].end if continuation else line.end
        entry_span = LineIndex(raw).span(line.start, entry_end)

        value_rel = text.find(":") + 1
        token = text[value_rel:]
        leading = len(token) - len(token.lstrip(" \t"))
        token_body = token.strip()
        value_start = line.start + value_rel + leading
        value_end = value_start + len(token_body.encode("utf-8"))
        value_span = LineIndex(raw).span(value_start, value_end) if value_end > value_start else None

        kind = "null"
        scalar: str | None = None
        items: tuple[str, ...] = ()
        mapping_keys: tuple[str, ...] = ()
        quoted = False
        body_text = value_text.strip()

        try:
            if body_text.startswith(("|", ">")):
                kind = "block_scalar"
                scalar = "\n".join(item.text.decode("utf-8") for item in continuation if item.text.strip())
            elif body_text.startswith("["):
                kind = "sequence"
                items = _flow_items(body_text)
            elif body_text.startswith("{"):
                raise ValueError("flow maps are unsupported")
            elif body_text.startswith(_UNSUPPORTED_PREFIXES):
                raise ValueError("active or unsupported YAML construct")
            elif body_text:
                kind, scalar = _classify_value(body_text)
                _, quoted = _decode_quoted(body_text) if body_text[:1] in {"'", '"'} else (scalar, False)
            else:
                nested = [item for item in continuation if item.text.strip()]
                if nested and all(_SEQUENCE_ITEM.match(item.text.decode("utf-8")) for item in nested):
                    kind = "sequence"
                    decoded_items: list[str] = []
                    for item in nested:
                        item_match = _SEQUENCE_ITEM.match(item.text.decode("utf-8"))
                        assert item_match is not None
                        raw_item = item_match.group(1).strip()
                        if raw_item.startswith(("{", "[")):
                            raise ValueError("nested collections are unsupported")
                        decoded, _ = _decode_quoted(raw_item)
                        decoded_items.append(decoded)
                    items = tuple(decoded_items)
                elif nested and any(_MAPPING_KEY.match(item.text.decode("utf-8")) for item in nested):
                    kind = "mapping"
                    keys: list[str] = []
                    for item in nested:
                        mapping_match = _MAPPING_KEY.match(item.text.decode("utf-8"))
                        if mapping_match is not None:
                            keys.append(mapping_match.group(1).strip())
                    mapping_keys = tuple(keys)
                else:
                    kind = "null"
        except ValueError:
            diagnostics.append(Diagnostic("frontmatter_unsupported_construct", "warning", subject_ref=key))
            fatal = True
            kind = "unsupported"

        entries.append(
            FrontmatterEntry(
                key=key,
                kind=kind,  # type: ignore[arg-type]
                span=entry_span,
                scalar=scalar,
                items=items,
                mapping_keys=mapping_keys,
                value_span=value_span,
                quoted=quoted,
                key_span=LineIndex(raw).span(line.start, line.start + len(key.encode("utf-8"))),
            )
        )
        if key == "id" and kind == "scalar" and scalar is not None:
            id_value = scalar
        index = continuation_end

    return entries, id_value, fatal


__all__ = ["FrontmatterParseResult", "parse_frontmatter"]
