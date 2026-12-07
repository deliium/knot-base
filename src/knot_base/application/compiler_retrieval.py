"""Grounded topic discovery over v1-04 retrieval, bounded per source section.

Queries are derived only from the frozen subject: headings, protected-group labels and a
short literal snippet. Original evidence wins over summaries; an empty or self-only result
never proves novelty.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Protocol, cast

from knot_base.domain.compilation import (
    PROTECTED_KINDS,
    SUBSTANCE_KINDS,
    TOPIC_TEXT_LIMIT,
    CompilationLimits,
    CompilationSnapshot,
    ConfidenceBasis,
    GroundedStatus,
    GroundedTopic,
    TopicGroup,
)
from knot_base.domain.results import Err, Ok, Result, err, ok
from knot_base.domain.retrieval import RetrievalLevel, RetrievalRequest
from knot_base.domain.retrieval_index import SearchOptions, SearchResponse, VerifiedCitation

_HEADING_PRIORITY = ("table", "formula", "code", "diagram", "image", "callout", "citation", "reference")
_SLUG = re.compile(r"[^a-z0-9]+")
_REFERENCE_LABELS = frozenset({"reference", "references", "sources", "bibliography", "citations"})


class CompilerSearch(Protocol):
    def search(self, request: RetrievalRequest, options: SearchOptions) -> Result[SearchResponse]: ...


@dataclass(frozen=True, slots=True)
class _DraftGroup:
    heading_path: tuple[str, ...]
    heading_text: str
    ordinals: list[int]
    kinds: list[str]
    snippets: list[str]


def normalize_label(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _slug(value: str) -> str:
    collapsed = _SLUG.sub("-", normalize_label(value)).strip("-")
    return collapsed[:48] or "section"


def _offset(snapshot: CompilationSnapshot) -> int:
    return 1 if snapshot.document.frontmatter.span is not None else 0


def _element_ordinal(snapshot: CompilationSnapshot, block_ordinal: int) -> int:
    return block_ordinal + _offset(snapshot)


def _kind_for(kinds: list[str]) -> str:
    present = set(kinds)
    for candidate in _HEADING_PRIORITY:
        if candidate in present:
            return candidate
    if "list" in present or "quote" in present:
        return "sequence"
    if "paragraph" in present:
        return "prose"
    return "mixed"


def _text_for(snapshot: CompilationSnapshot, ordinals: list[int], heading: str) -> str:
    parts: list[str] = [heading] if heading else []
    size = 0
    for ordinal in ordinals:
        element = snapshot.element(ordinal)
        piece = snapshot.raw[element.span.start_byte : element.span.end_byte]
        try:
            text = piece.decode("utf-8")
        except UnicodeDecodeError:
            text = piece.decode("utf-8", errors="replace")
        parts.append(text)
        size += len(text)
        if size >= TOPIC_TEXT_LIMIT:
            break
    return " ".join(part.strip() for part in parts if part.strip())[:TOPIC_TEXT_LIMIT]


def _finalize(snapshot: CompilationSnapshot, draft: _DraftGroup, index: int) -> TopicGroup:
    kinds = draft.kinds or ["paragraph"]
    kind = _kind_for(kinds)
    heading_path = draft.heading_path
    if len(heading_path) == 1 and normalize_label(heading_path[0]) == normalize_label(snapshot.title):
        heading_path = ()
    last = normalize_label(heading_path[-1]) if heading_path else ""
    if not heading_path:
        kind = "overview"
    elif last in _REFERENCE_LABELS:
        kind = "reference"
    substantive = sum(1 for kind_name in kinds if kind_name in SUBSTANCE_KINDS) >= 2 or any(
        kind_name in PROTECTED_KINDS for kind_name in kinds
    )
    heading_slug = _slug(heading_path[-1]) if heading_path else "overview"
    return TopicGroup(
        key=f"topic-{index:03d}-{heading_slug}",
        heading_path=heading_path,
        ordinals=tuple(draft.ordinals),
        kind=kind,
        text=_text_for(snapshot, draft.ordinals, draft.heading_text),
        protected=any(kind_name in PROTECTED_KINDS for kind_name in kinds),
        substantive=substantive,
    )


def topic_groups(snapshot: CompilationSnapshot) -> tuple[TopicGroup, ...]:
    groups: list[TopicGroup] = []
    current: _DraftGroup | None = None
    stack: list[tuple[int, str]] = []
    for block in snapshot.document.blocks:
        ordinal = _element_ordinal(snapshot, block.ordinal)
        if block.kind == "heading":
            if current is not None:
                groups.append(_finalize(snapshot, current, len(groups)))
            level = block.level or 1
            stack = [item for item in stack if item[0] < level]
            stack.append((level, block.heading_text or ""))
            current = _DraftGroup(
                heading_path=tuple(text for _level, text in stack if text),
                heading_text=block.heading_text or "",
                ordinals=[ordinal],
                kinds=[block.kind],
                snippets=[],
            )
            continue
        if current is None:
            current = _DraftGroup(heading_path=(), heading_text="", ordinals=[], kinds=[], snippets=[])
        current.ordinals.append(ordinal)
        current.kinds.append(block.kind)
    if current is not None:
        groups.append(_finalize(snapshot, current, len(groups)))
    return tuple(groups)


def _query_for(group: TopicGroup, title: str) -> str:
    heading = group.heading_path[-1] if group.heading_path else title
    snippet = group.text
    if heading:
        snippet = re.sub(re.escape(heading), "", snippet, count=1).strip()
    terms = f"{heading} {snippet}".split()
    query = " ".join(terms[:20])[:200].strip()
    return query or title


def _exact_alias(snapshot: CompilationSnapshot, group: TopicGroup) -> bool:
    if not group.heading_path:
        return False
    label = normalize_label(group.heading_path[-1])
    for note_id, _path, title, aliases, _hash in snapshot.known_notes:
        if note_id == snapshot.note_id:
            continue
        names = {normalize_label(title), *(normalize_label(alias) for alias in aliases)}
        if label in names:
            return True
    return False


def _citations(response: SearchResponse) -> tuple[VerifiedCitation, ...]:
    unique: dict[tuple[str, int, int, str], VerifiedCitation] = {}
    for hit in response.hits:
        citation = hit.citation
        key = (
            str(citation.note_id),
            citation.span.start_byte,
            citation.span.end_byte,
            citation.result_type,
        )
        unique.setdefault(key, citation)
    return tuple(unique[key] for key in sorted(unique))


def _options(query: str, *, level: RetrievalLevel, graph: bool) -> SearchOptions:
    return SearchOptions(
        query=query,
        limit=5,
        level=level,
        graph=graph,
        context_tokens=1024,
        context_bytes=4096,
        context_characters=2048,
    )


def gather_grounded_topics(
    snapshot: CompilationSnapshot,
    search: CompilerSearch,
    policy: CompilationLimits,
    *,
    allow_graph: bool = False,
) -> Result[tuple[GroundedTopic, ...]]:
    groups = topic_groups(snapshot)
    if len(groups) > policy.max_topic_groups:
        return err("INVALID_ARGUMENT")
    results: list[GroundedTopic] = []
    calls = 0
    for group in groups:
        if calls >= policy.max_retrieval_calls:
            results.append(
                GroundedTopic(
                    group=group,
                    query="",
                    revision=snapshot.revision,
                    generation="",
                    status="partial",
                    diagnostics=("BUDGET_EXHAUSTED",),
                )
            )
            continue
        query = _query_for(group, snapshot.title)
        request = RetrievalRequest(query=query, limit=5, at=snapshot.revision, level="L0_DIRECT")
        calls += 1
        first = search.search(request, _options(query, level="L0_DIRECT", graph=False))
        if isinstance(first, Err):
            code = first.error.code
            failure_status: GroundedStatus = "stale" if code == "STALE_REVISION" else "unavailable"
            results.append(
                GroundedTopic(
                    group=group,
                    query=query,
                    revision=snapshot.revision,
                    generation="",
                    status=failure_status,
                    diagnostics=(code,),
                )
            )
            continue
        response = first.value
        effective = response.effective_level
        if not response.hits and calls < policy.max_retrieval_calls:
            calls += 1
            level: RetrievalLevel = "L1_STRUCTURAL"
            second = search.search(
                RetrievalRequest(query=query, limit=5, at=snapshot.revision, level=level),
                _options(query, level=level, graph=False),
            )
            if isinstance(second, Ok):
                response = second.value
                effective = response.effective_level
        citations = _citations(response)
        self_hits = sum(1 for citation in citations if citation.note_id == snapshot.note_id)
        nonself = tuple(citation for citation in citations if citation.note_id != snapshot.note_id)
        if allow_graph and not nonself and calls < policy.max_retrieval_calls and effective != "L0_DIRECT":
            calls += 1
            graph_response = search.search(
                RetrievalRequest(query=query, limit=5, at=snapshot.revision, level="L1_STRUCTURAL"),
                _options(query, level="L1_STRUCTURAL", graph=True),
            )
            if isinstance(graph_response, Ok):
                response = graph_response.value
                citations = _citations(response)
                self_hits = sum(1 for citation in citations if citation.note_id == snapshot.note_id)
                nonself = tuple(citation for citation in citations if citation.note_id != snapshot.note_id)
        if nonself:
            confidence = "grounded_hit"
            status = "partial" if response.partial else "grounded"
        else:
            # Self citations ground the source but prove no novelty. A completed global
            # lookup with only self hits is still a complete check, not a failure.
            confidence = "unresolved"
            status = "partial" if response.partial else "empty"
        if _exact_alias(snapshot, group):
            confidence = "exact_alias"
        diagnostics: tuple[str, ...] = ()
        if response.partial:
            diagnostics = ("PARTIAL_COVERAGE",)
        results.append(
            GroundedTopic(
                group=group,
                query=query,
                revision=snapshot.revision,
                generation=response.generation,
                citations=citations,
                self_hits=self_hits,
                status=cast(GroundedStatus, status),
                confidence=cast(ConfidenceBasis, confidence),
                partial=response.partial,
                diagnostics=diagnostics,
            )
        )
    return ok(tuple(results))


__all__ = ["CompilerSearch", "gather_grounded_topics", "normalize_label", "topic_groups"]
