"""Grounded retrieval values and the adaptive escalation policy.

Retrieval is derived and rebuildable. A candidate always names its owning canonical
note UUID, the derived structural node, the source span and the path that produced
it. Semantic similarity alone can never assert a canonical knowledge relationship.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from knot_base.domain.identity import ContentHash, NoteId, Revision, StructuralNodeId
from knot_base.domain.records import EvidenceRef
from knot_base.domain.results import Result, err, ok
from knot_base.domain.structure import SourceSpan

RetrievalLevel = Literal["L0_DIRECT", "L1_STRUCTURAL", "L2_REASONING", "L3_DEEP"]
EvidenceOrigin = Literal["canonical_note", "source_original", "derived_index", "synthetic_summary"]
RetrievalPath = Literal["direct", "structural", "lexical", "semantic", "graph", "hybrid"]
RetrievalResultType = Literal["note", "section", "block", "evidence"]

RETRIEVAL_SCHEMA_VERSION = 1
RETRIEVAL_LEVELS = ("L0_DIRECT", "L1_STRUCTURAL", "L2_REASONING", "L3_DEEP")
LEVEL_ORDER: dict[RetrievalLevel, int] = {
    "L0_DIRECT": 0,
    "L1_STRUCTURAL": 1,
    "L2_REASONING": 2,
    "L3_DEEP": 3,
}
EVIDENCE_ORIGINS = frozenset({"canonical_note", "source_original", "derived_index", "synthetic_summary"})
RETRIEVAL_PATHS = frozenset({"direct", "structural", "lexical", "semantic", "graph", "hybrid"})
RETRIEVAL_RESULT_TYPES = frozenset({"note", "section", "block", "evidence"})


def level_requires_llm(level: RetrievalLevel) -> bool:
    """Only the optional reasoning levels may request a generative model."""

    _check_level(level)
    return level in {"L2_REASONING", "L3_DEEP"}


def level_requires_semantic_index(level: RetrievalLevel) -> bool:
    """L3 optionally deepens retrieval with a semantic index; L0-L2 do not require it."""

    _check_level(level)
    return level == "L3_DEEP"


def _check_level(level: str) -> None:
    if level not in RETRIEVAL_LEVELS:
        raise ValueError("unknown retrieval level")


@dataclass(frozen=True, slots=True)
class RetrievalCandidate:
    """A grounded retrieval hit. Citations cannot be produced without a note span."""

    note_id: NoteId
    note_content_hash: ContentHash
    node_id: StructuralNodeId
    span: SourceSpan
    result_type: RetrievalResultType
    score: float
    rank: int
    path: RetrievalPath
    origin: EvidenceOrigin
    evidence: EvidenceRef | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(self.score):
            raise ValueError("retrieval score must be finite")
        if self.rank < 0:
            raise ValueError("retrieval rank must be nonnegative")
        if self.result_type not in RETRIEVAL_RESULT_TYPES:
            raise ValueError("unknown retrieval result type")
        if self.path not in RETRIEVAL_PATHS:
            raise ValueError("unknown retrieval path")
        if self.origin not in EVIDENCE_ORIGINS:
            raise ValueError("unknown evidence origin")
        if self.origin == "source_original" and self.evidence is None:
            raise ValueError("source evidence requires an EvidenceRef")

    @property
    def is_synthetic(self) -> bool:
        return self.origin == "synthetic_summary"


@dataclass(frozen=True, slots=True)
class RetrievalRequest:
    query: str
    limit: int
    at: Revision
    level: RetrievalLevel = "L1_STRUCTURAL"
    relation_types: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("retrieval query text is required")
        if self.limit <= 0 or self.limit > 10_000:
            raise ValueError("retrieval limit is out of range")
        if not self.at:
            raise ValueError("retrieval revision is required")
        _check_level(self.level)
        if any(not relation.strip() for relation in self.relation_types):
            raise ValueError("graph relation types must be nonempty")


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    """A bounded, ranked result or an explicit abstention with diagnostics."""

    schema_version: int
    query: str
    at: Revision
    level: RetrievalLevel
    candidates: tuple[RetrievalCandidate, ...]
    abstained: bool = False
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.schema_version != RETRIEVAL_SCHEMA_VERSION:
            raise ValueError("unsupported retrieval schema version")
        if not self.query.strip():
            raise ValueError("retrieval query text is required")
        if not self.at:
            raise ValueError("retrieval revision is required")
        _check_level(self.level)
        if self.abstained:
            if self.candidates:
                raise ValueError("an abstention cannot contain candidates")
            if not self.diagnostics:
                raise ValueError("an abstention requires diagnostics")
            return
        if not self.candidates:
            raise ValueError("an empty retrieval must abstain explicitly")
        ranks = [candidate.rank for candidate in self.candidates]
        if len(ranks) != len(set(ranks)):
            raise ValueError("retrieval ranks must be unique")
        if ranks != sorted(ranks):
            raise ValueError("retrieval candidates must be ordered by rank")


@dataclass(frozen=True, slots=True)
class RetrievalCapabilities:
    """Optional capabilities available to a retrieval session."""

    llm_available: bool = False
    semantic_index_available: bool = False


@dataclass(frozen=True, slots=True)
class AdaptiveRetrievalPolicy:
    """Bounded L0-L3 escalation with explicit optional-capability gates."""

    max_level: RetrievalLevel = "L1_STRUCTURAL"
    allow_llm: bool = False

    def __post_init__(self) -> None:
        _check_level(self.max_level)

    def supports(self, level: RetrievalLevel, capabilities: RetrievalCapabilities) -> bool:
        _check_level(level)
        if LEVEL_ORDER[level] > LEVEL_ORDER[self.max_level]:
            return False
        if level_requires_llm(level) and not (self.allow_llm and capabilities.llm_available):
            return False
        if level_requires_semantic_index(level):
            return capabilities.semantic_index_available
        return True

    def escalate(
        self,
        current: RetrievalLevel,
        requested: RetrievalLevel,
        capabilities: RetrievalCapabilities,
    ) -> Result[RetrievalLevel]:
        _check_level(current)
        _check_level(requested)
        if LEVEL_ORDER[requested] <= LEVEL_ORDER[current]:
            return err("INVALID_ARGUMENT")
        if LEVEL_ORDER[requested] != LEVEL_ORDER[current] + 1:
            return err("POLICY_DENIED")
        if not self.supports(requested, capabilities):
            return err("UNAVAILABLE")
        return ok(requested)
