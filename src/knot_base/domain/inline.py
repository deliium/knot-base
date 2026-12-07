"""Inline reference recognition with masking for code, HTML comments and math.

Links inside code, comments or formulas are data, not live syntax. Nothing is resolved,
fetched or executed here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from knot_base.domain.diagnostics import Diagnostic, DiagnosticBag
from knot_base.domain.limits import MAX_INLINE_REFS_PER_BLOCK, MAX_LINK_TARGET_CHARS
from knot_base.domain.markdown import (
    InlineRef,
    LineIndex,
    MarkdownBlock,
    MarkdownLinkTarget,
    WikilinkTarget,
)
from knot_base.domain.structure import SourceSpan

_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".avif"})
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_PROTECTED = frozenset({"code", "diagram", "formula", "html_comment", "raw"})


@dataclass(frozen=True, slots=True)
class InlineScanResult:
    blocks: tuple[MarkdownBlock, ...]
    inline_refs: tuple[InlineRef, ...]
    exempt_spans: tuple[SourceSpan, ...]
    diagnostics: tuple[Diagnostic, ...]


@dataclass(frozen=True, slots=True)
class _Candidate:
    start: int
    end: int
    ref: InlineRef


def _byte_offset(text: str, position: int) -> int:
    return len(text[:position].encode("utf-8"))


def _mask(text: str, bag: DiagnosticBag) -> tuple[list[bool], list[tuple[int, int]]]:
    masked = [False] * len(text)
    exempt: list[tuple[int, int]] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            index += 2
            continue
        if char == "`":
            run = 1
            while index + run < len(text) and text[index + run] == "`":
                run += 1
            closing = text.find("`" * run, index + run)
            if closing >= 0:
                for position in range(index, closing + run):
                    masked[position] = True
                exempt.append((index, closing + run))
                index = closing + run
                continue
            index += run
            continue
        if text.startswith("<!--", index):
            closing = text.find("-->", index + 4)
            if closing >= 0:
                for position in range(index, closing + 3):
                    masked[position] = True
                exempt.append((index, closing + 3))
                index = closing + 3
                continue
            index += 4
            continue
        if char == "$" and not text.startswith("$$", index):
            closing = text.find("$", index + 1)
            if closing > index + 1:
                for position in range(index, closing + 1):
                    masked[position] = True
                exempt.append((index, closing + 1))
                index = closing + 1
                continue
        index += 1
    return masked, exempt


def _unmasked(masked: list[bool], index: int) -> bool:
    return not masked[index]


def _find_unescaped(text: str, needle: str, start: int) -> int:
    index = start
    while index < len(text):
        if text.startswith(needle, index) and (index == 0 or text[index - 1] != "\\"):
            return index
        index += 1
    return -1


def _wikilink(
    text: str,
    masked: list[bool],
    index: int,
    raw: bytes,
    block: MarkdownBlock,
    bag: DiagnosticBag,
) -> _Candidate | None:
    close = _find_unescaped(text, "]]", index + 2)
    if close < 0:
        bag.add(Diagnostic("unclosed_wikilink", "warning", span=_span(raw, block, text, index, len(text))))
        return None
    embed = index > 0 and text[index - 1] == "!" and not masked[index - 1]
    start = index - 1 if embed else index
    inner = text[index + 2 : close]
    alias: str | None = None
    pipe = inner.find("|")
    if pipe >= 0:
        alias = inner[pipe + 1 :]
        inner = inner[:pipe]
    heading: str | None = None
    block_id: str | None = None
    if "#" in inner:
        path_part, anchor = inner.split("#", 1)
        if anchor.startswith("^"):
            block_id = anchor[1:]
        elif anchor:
            heading = anchor
    else:
        path_part = inner
    path_part = path_part.strip()
    if len(path_part) > MAX_LINK_TARGET_CHARS:
        bag.add(Diagnostic("link_target_too_long", "warning", span=_span(raw, block, text, start, close + 2)))
        return None
    if not path_part and not heading and not block_id:
        bag.add(Diagnostic("empty_link_target", "warning", span=_span(raw, block, text, start, close + 2)))
        return None
    kind = "embed" if embed else "wikilink"
    ref = InlineRef(
        kind,  # type: ignore[arg-type]
        _span(raw, block, text, start, close + 2),
        wikilink=WikilinkTarget(path_part, heading, block_id, alias),
    )
    return _Candidate(start, close + 2, ref)


def _markdown_link(
    text: str,
    masked: list[bool],
    index: int,
    raw: bytes,
    block: MarkdownBlock,
    bag: DiagnosticBag,
) -> _Candidate | None:
    depth = 1
    cursor = index + 1
    while cursor < len(text) and depth:
        if text[cursor] == "\\":
            cursor += 2
            continue
        if text[cursor] == "[":
            depth += 1
        elif text[cursor] == "]":
            depth -= 1
        cursor += 1
    if depth or cursor >= len(text) or text[cursor] != "(":
        return None
    close = cursor + 1
    parens = 1
    while close < len(text) and parens:
        if text[close] == "\\":
            close += 2
            continue
        if text[close] == "(":
            parens += 1
        elif text[close] == ")":
            parens -= 1
        close += 1
    if parens:
        bag.add(Diagnostic("malformed_embed", "warning", span=_span(raw, block, text, index, len(text))))
        return None
    is_image = index > 0 and text[index - 1] == "!" and not masked[index - 1]
    start = index - 1 if is_image else index
    label = text[index + 1 : cursor - 1]
    inner = text[cursor + 1 : close - 1].strip()
    title: str | None = None
    destination = inner
    if inner.startswith('"') and inner.endswith('"') and len(inner) > 1:
        destination = ""
        title = inner[1:-1]
    elif ' "' in inner:
        destination, _, rest = inner.partition(' "')
        title = rest.rstrip('"')
    destination = destination.strip()
    if len(destination) > MAX_LINK_TARGET_CHARS:
        bag.add(Diagnostic("link_target_too_long", "warning", span=_span(raw, block, text, start, close)))
        return None
    ref = InlineRef(
        "image" if is_image else "markdown_link",
        _span(raw, block, text, start, close),
        markdown_link=MarkdownLinkTarget(label, destination, title, is_image),
    )
    return _Candidate(start, close, ref)


def _citation(
    text: str,
    index: int,
    raw: bytes,
    block: MarkdownBlock,
) -> list[_Candidate]:
    close = text.find("]", index + 2)
    if close < 0:
        return []
    inner = text[index + 1 : close]
    if not inner.startswith("@"):
        return []
    candidates: list[_Candidate] = []
    for part in inner.split(";"):
        piece = part.strip()
        if not piece.startswith("@"):
            continue
        body = piece[1:]
        key, _, locator_text = body.partition(",")
        key = key.strip()
        locator = locator_text.strip() or None
        if not key:
            continue
        ref = InlineRef(
            "citation",
            _span(raw, block, text, index, close + 1),
            citation_key=key,
            citation_locator=locator,
        )
        candidates.append(_Candidate(index, close + 1, ref))
    return candidates


def _span(raw: bytes, block: MarkdownBlock, text: str, start: int, end: int) -> SourceSpan:
    base = block.span.start_byte
    return LineIndex(raw).span(base + _byte_offset(text, start), base + _byte_offset(text, end))


def _is_image(target: str) -> bool:
    path = target.split("|")[0].split("#")[0]
    dot = path.rfind(".")
    return dot > 0 and path[dot:].lower() in _IMAGE_EXTENSIONS


def _scan_block(
    raw: bytes,
    block: MarkdownBlock,
    bag: DiagnosticBag,
) -> tuple[list[_Candidate], list[tuple[int, int]]]:
    if block.kind in _PROTECTED:
        return [], []
    try:
        text = raw[block.span.start_byte : block.span.end_byte].decode("utf-8")
    except UnicodeDecodeError:
        return [], []
    masked, exempt = _mask(text, bag)
    candidates: list[_Candidate] = []
    index = 0
    while index < len(text):
        if not _unmasked(masked, index):
            index += 1
            continue
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == "[":
            if text.startswith("[[", index):
                found = _wikilink(text, masked, index, raw, block, bag)
                if found is not None:
                    candidates.append(found)
                    index = found.end
                    continue
            elif text.startswith("[@", index):
                found_citations = _citation(text, index, raw, block)
                if found_citations:
                    candidates.extend(found_citations)
                    index = found_citations[-1].end
                    continue
            elif text.startswith("[^", index):
                close = text.find("]", index + 2)
                if close > index + 2:
                    label = text[index + 2 : close]
                    ref = InlineRef(
                        "footnote_ref",
                        _span(raw, block, text, index, close + 1),
                        footnote_label=label,
                    )
                    candidates.append(_Candidate(index, close + 1, ref))
                    index = close + 1
                    continue
            found_link = _markdown_link(text, masked, index, raw, block, bag)
            if found_link is not None:
                candidates.append(found_link)
                index = found_link.end
                continue
        elif char == "<":
            close = text.find(">", index + 1)
            if close > index + 1:
                target = text[index + 1 : close]
                if _SCHEME.match(target):
                    ref = InlineRef(
                        "autolink",
                        _span(raw, block, text, index, close + 1),
                        markdown_link=MarkdownLinkTarget(target, target, None, False),
                    )
                    candidates.append(_Candidate(index, close + 1, ref))
                    index = close + 1
                    continue
        index += 1

    # Preserve inline math as a reference while never treating its content as links.
    for start, end in exempt:
        if text[start] == "$":
            candidates.append(
                _Candidate(
                    start,
                    end,
                    InlineRef("math_inline", _span(raw, block, text, start, end)),
                )
            )
    candidates.sort(key=lambda item: (item.start, item.end))
    limited = candidates[:MAX_INLINE_REFS_PER_BLOCK]
    return limited, exempt


def scan_inline_refs(raw: bytes, blocks: tuple[MarkdownBlock, ...]) -> InlineScanResult:
    bag = DiagnosticBag()
    all_refs: list[InlineRef] = []
    exempt_spans: list[SourceSpan] = []
    upgraded: list[MarkdownBlock] = []
    for block in blocks:
        candidates, exempt = _scan_block(raw, block, bag)
        refs = tuple(candidate.ref for candidate in candidates)
        text = raw[block.span.start_byte : block.span.end_byte].decode("utf-8", errors="replace")
        for start, end in exempt:
            exempt_spans.append(_span(raw, block, text, start, end))
        kind = block.kind
        if block.kind == "paragraph" and len(refs) == 1:
            ref = refs[0]
            if ref.kind == "embed" and ref.wikilink is not None:
                kind = "image" if _is_image(ref.wikilink.path_part) else "attachment"
            elif ref.kind == "wikilink":
                kind = "link"
            elif ref.kind == "citation":
                kind = "citation"
        if block.kind == "paragraph" and len(refs) > 1:
            kind = "paragraph"
        upgraded.append(replace(block, kind=kind, inline_refs=refs))
        all_refs.extend(refs)
    all_refs.sort(key=lambda item: item.span.start_byte)
    return InlineScanResult(
        blocks=tuple(upgraded),
        inline_refs=tuple(all_refs),
        exempt_spans=tuple(sorted(exempt_spans, key=lambda item: item.start_byte)),
        diagnostics=bag.items(),
    )


def is_image_target(target: str) -> bool:
    return _is_image(target)
