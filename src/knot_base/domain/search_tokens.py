# ruff: noqa: RUF001, RUF002
"""Deterministic, dependency-free search tokenization for RU/EN text.

This is deliberately a small lexical heuristic, not a morphology engine. Normal
letter/digit terms use Unicode NFC + casefold with ``ё`` folded to ``е`` in the search
channel only. A bounded Russian suffix channel adds low-weight stem aliases; it does not
claim to understand irregular forms. Exact symbols (UUIDs, paths, code identifiers and
punctuation-bearing names) travel through a separate surface channel so SQLite
punctuation cannot change their identity.

Stored source bytes and citation coordinates are never normalized here.
"""

from __future__ import annotations

import re
import unicodedata

TOKENIZER_VERSION = "knot-base-search-tokens-v1"
MAX_QUERY_BYTES = 2 * 1024
MAX_QUERY_TERMS = 32
MAX_TERM_CHARS = 128
MAX_TEXT_BYTES = 64 * 1024
SURFACE_PREFIX = "x"

# Longest suffix first so ``ами`` wins over ``и``.
RU_SUFFIXES: tuple[str, ...] = ("ами", "ями", "ого", "ему", "ах", "ях", "ы", "и")

_YO_FOLD = {ord("ё"): "е"}
_LETTER_TERM = re.compile(r"[^\W_]+", re.UNICODE)
_SURFACE_RUN = re.compile(r"\S+", re.UNICODE)


def fold(text: str) -> str:
    """NFC-normalize and casefold without touching the stored bytes."""

    return unicodedata.normalize("NFC", text).casefold().translate(_YO_FOLD)


def _bounded(text: str) -> str:
    if len(text) > MAX_TERM_CHARS:
        return text[:MAX_TERM_CHARS]
    return text


def is_wholly_cyrillic(term: str) -> bool:
    letters = [char for char in term if char.isalpha()]
    return bool(letters) and all("\u0400" <= char <= "\u04ff" for char in letters)


def tokenize(text: str) -> tuple[str, ...]:
    """Return normalized distinct letter/digit terms in first-seen order."""

    if not isinstance(text, str):
        raise ValueError("search text must be a string")
    if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise ValueError("search text is too large")
    seen: dict[str, None] = {}
    for match in _LETTER_TERM.finditer(fold(text)):
        term = _bounded(match.group(0))
        if term:
            seen.setdefault(term, None)
        if len(seen) >= MAX_QUERY_TERMS * 8:
            break
    return tuple(seen)


def query_terms(text: str) -> tuple[str, ...]:
    """Tokenize a query and enforce the documented byte and term bounds."""

    if not isinstance(text, str):
        raise ValueError("search text must be a string")
    if len(text.encode("utf-8")) > MAX_QUERY_BYTES:
        raise ValueError("query is too large")
    terms = tokenize(text)
    if len(terms) > MAX_QUERY_TERMS:
        raise ValueError("query has too many terms")
    return terms


def surface_symbols(text: str) -> tuple[str, ...]:
    """Return exact, punctuation-bearing runs that the lexical channel would split.

    A run must contain at least one letter or digit and at least one non-alnum,
    non-underscore character. Whitespace is the only separator, so ``C++`` and
    ``FooBar::read_value`` stay intact.
    """

    if not isinstance(text, str):
        raise ValueError("search text must be a string")
    if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise ValueError("search text is too large")
    symbols: dict[str, None] = {}
    for match in _SURFACE_RUN.finditer(unicodedata.normalize("NFC", text)):
        run = match.group(0)
        if not any(char.isalnum() for char in run):
            continue
        if all(char.isalnum() or char == "_" for char in run):
            continue
        symbols.setdefault(_bounded(run), None)
        if len(symbols) >= MAX_QUERY_TERMS * 8:
            break
    return tuple(symbols)


def surface_token(symbol: str) -> str:
    """Encode one exact symbol as a stable ASCII-only FTS token."""

    return SURFACE_PREFIX + symbol.encode("utf-8").hex()


def ru_stems(term: str) -> tuple[str, ...]:
    """Return the unchanged term plus bounded Cyrillic suffix-stem aliases."""

    if not is_wholly_cyrillic(term):
        return (term,)
    stems: list[str] = [term]
    for suffix in RU_SUFFIXES:
        if not term.endswith(suffix):
            continue
        stem = term[: -len(suffix)]
        if len(stem) >= 4 and stem not in stems:
            stems.append(stem)
        break
    return tuple(stems)


def match_expression(terms: tuple[str, ...]) -> str:
    """Compile an OR of quoted terms for SQLite FTS5; never empty."""

    quoted = []
    for term in terms:
        if not term:
            continue
        escaped = '"'.join(term.split('"'))
        quoted.append(f'"{escaped}"')
    return " OR ".join(quoted)


__all__ = [
    "MAX_QUERY_BYTES",
    "MAX_QUERY_TERMS",
    "MAX_TERM_CHARS",
    "MAX_TEXT_BYTES",
    "RU_SUFFIXES",
    "SURFACE_PREFIX",
    "TOKENIZER_VERSION",
    "fold",
    "is_wholly_cyrillic",
    "match_expression",
    "query_terms",
    "ru_stems",
    "surface_symbols",
    "surface_token",
    "tokenize",
]
