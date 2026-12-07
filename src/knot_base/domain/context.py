"""Context assembly contracts with strict budget and expansion boundaries.

This module defines values only; v1-01 does not implement a production context
builder. Later retrieval plans consume these interfaces and must not bypass budgets,
evidence grounding or approval boundaries.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from knot_base.domain.identity import NoteId, Revision, StructuralNodeId
from knot_base.domain.retrieval import (
    EVIDENCE_ORIGINS,
    EvidenceOrigin,
    RetrievalCandidate,
    RetrievalLevel,
)
from knot_base.domain.structure import SourceSpan

CONTEXT_SCHEMA_VERSION = 1
MAX_STRUCTURAL_DEPTH = 16
MAX_GRAPH_DEPTH = 8
MAX_GRAPH_CANDIDATES = 10_000
EVIDENCE_PRIORITY = {
    "canonical_note": 0,
    "source_original": 0,
    "derived_index": 1,
    "synthetic_summary": 2,
}


class TokenCounter(Protocol):
    @property
    def name(self) -> str: ...

    def count(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class CodepointTokenCounter:
    """Deterministic fallback used when no reviewed tokenizer is configured."""

    name: str = "codepoint-fallback-v1"

    def count(self, text: str) -> int:
        return len(text)


@dataclass(frozen=True, slots=True)
class Utf8ByteEstimateTokenCounter:
    """Conservative offline estimate: one token per three UTF-8 bytes.

    This is deliberately labelled as an estimate. It is not a model tokenizer and must
    not be used to promise an exact model context window.
    """

    name: str = "utf8-byte-estimate-v1"

    def count(self, text: str) -> int:
        return (len(text.encode("utf-8")) + 2) // 3


@dataclass(frozen=True, slots=True)
class ContextBudget:
    max_tokens: int
    max_bytes: int
    max_characters: int
    reserve_tokens: int = 0
    tokenizer: TokenCounter = field(default_factory=CodepointTokenCounter)

    def __post_init__(self) -> None:
        if self.max_tokens <= 0 or self.max_bytes <= 0 or self.max_characters <= 0:
            raise ValueError("context budget limits must be positive")
        if self.reserve_tokens < 0 or self.reserve_tokens >= self.max_tokens:
            raise ValueError("reserved tokens must be nonnegative and below the limit")
        if not self.tokenizer.name.strip():
            raise ValueError("tokenizer name is required")

    @property
    def available_tokens(self) -> int:
        return self.max_tokens - self.reserve_tokens

    def measure(self, text: str) -> tuple[int, int, int]:
        return self.tokenizer.count(text), len(text.encode("utf-8")), len(text)


@dataclass(frozen=True, slots=True)
class ContextExpansionPolicy:
    include_parent: bool = True
    include_siblings: bool = False
    include_children: bool = True
    max_structural_depth: int = 1
    max_graph_depth: int = 1
    max_graph_candidates: int = 8
    allowed_relations: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if self.max_structural_depth < 0 or self.max_structural_depth > MAX_STRUCTURAL_DEPTH:
            raise ValueError("structural expansion depth is out of range")
        if self.max_graph_depth < 0 or self.max_graph_depth > MAX_GRAPH_DEPTH:
            raise ValueError("graph expansion depth is out of range")
        if self.max_graph_candidates < 0 or self.max_graph_candidates > MAX_GRAPH_CANDIDATES:
            raise ValueError("graph candidate limit is out of range")
        if any(not relation.strip() for relation in self.allowed_relations):
            raise ValueError("graph relation names must be nonempty")


@dataclass(frozen=True, slots=True)
class ContextSegment:
    note_id: NoteId
    node_id: StructuralNodeId
    span: SourceSpan
    text: str
    origin: EvidenceOrigin

    def __post_init__(self) -> None:
        if not self.text:
            raise ValueError("context segment text is required")
        if self.origin not in EVIDENCE_ORIGINS:
            raise ValueError("unknown context evidence origin")

    @property
    def priority(self) -> int:
        return evidence_priority(self.origin)


def evidence_priority(origin: str) -> int:
    try:
        return EVIDENCE_PRIORITY[origin]
    except KeyError as exc:
        raise ValueError("unknown evidence origin") from exc


def spans_overlap(left: SourceSpan, right: SourceSpan) -> bool:
    return left.start_byte < right.end_byte and right.start_byte < left.end_byte


def deduplicate_segments(segments: tuple[ContextSegment, ...]) -> tuple[ContextSegment, ...]:
    """Drop overlapping parent/child spans, preferring original evidence over summaries."""

    ordered = sorted(
        segments,
        key=lambda segment: (
            segment.priority,
            segment.span.start_byte,
            str(segment.note_id),
            str(segment.node_id),
        ),
    )
    kept: list[ContextSegment] = []
    for segment in ordered:
        if any(segment.note_id == existing.note_id and spans_overlap(segment.span, existing.span) for existing in kept):
            continue
        kept.append(segment)
    return tuple(kept)


@dataclass(frozen=True, slots=True)
class ContextRequest:
    query: str
    at: Revision
    level: RetrievalLevel
    candidates: tuple[RetrievalCandidate, ...]
    budget: ContextBudget
    policy: ContextExpansionPolicy = field(default_factory=ContextExpansionPolicy)

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("context query text is required")
        if not self.at:
            raise ValueError("context revision is required")
        if self.level not in {"L0_DIRECT", "L1_STRUCTURAL", "L2_REASONING", "L3_DEEP"}:
            raise ValueError("unknown retrieval level")
        if len(self.candidates) > 10_000:
            raise ValueError("context candidate limit is out of range")


@dataclass(frozen=True, slots=True)
class ContextBundle:
    schema_version: int
    budget: ContextBudget
    segments: tuple[ContextSegment, ...]
    used_tokens: int
    used_bytes: int
    used_characters: int
    abstained: bool = False
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.schema_version != CONTEXT_SCHEMA_VERSION:
            raise ValueError("unsupported context schema version")
        if min(self.used_tokens, self.used_bytes, self.used_characters) < 0:
            raise ValueError("context usage must be nonnegative")
        if self.used_tokens > self.budget.max_tokens:
            raise ValueError("context token budget exceeded")
        if self.used_bytes > self.budget.max_bytes:
            raise ValueError("context byte budget exceeded")
        if self.used_characters > self.budget.max_characters:
            raise ValueError("context character budget exceeded")
        if self.abstained:
            if self.segments:
                raise ValueError("an abstention cannot contain context segments")
            if not self.diagnostics:
                raise ValueError("an abstention requires diagnostics")
            return
        if not self.segments:
            raise ValueError("an empty context must abstain explicitly")
        for segment in self.segments:
            tokens, byte_count, character_count = self.budget.measure(segment.text)
            if tokens + byte_count + character_count == 0:
                raise ValueError("context segments must not be empty")
