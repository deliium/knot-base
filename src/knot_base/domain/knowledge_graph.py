"""Graph query values and bounded traversal result contracts.

The graph is derived and disposable. It contains only confirmed typed relations; inferred
candidates and navigation links live outside this adjacency. Nothing here writes to the
vault or turns similarity into a fact.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from knot_base.domain.identity import Revision
from knot_base.domain.knowledge import (
    Endpoint,
    EvidenceId,
    RelationId,
    RelationKind,
    TemporalContext,
)

GraphDirection = Literal["out", "in", "both"]
StepDirection = Literal["forward", "reverse"]
PathState = Literal["found", "no_path", "budget_exhausted", "incomplete_snapshot"]

DEFAULT_MAX_DEPTH = 3
DEFAULT_MAX_NODES = 250
DEFAULT_MAX_EDGES = 1_000
HARD_MAX_DEPTH = 8
HARD_MAX_NODES = 1_000
HARD_MAX_EDGES = 5_000
MAX_NEIGHBOR_OUTPUT = 100
PAIR_RANGE = 20


@dataclass(frozen=True, slots=True)
class GraphQuery:
    at: Revision
    kinds: tuple[RelationKind, ...] = ()
    direction: GraphDirection = "out"
    as_of: str | None = None
    observed_by: str | None = None
    software_version: tuple[str, str] | None = None
    max_depth: int = DEFAULT_MAX_DEPTH
    max_nodes: int = DEFAULT_MAX_NODES
    max_edges: int = DEFAULT_MAX_EDGES
    max_degree: int | None = None

    def __post_init__(self) -> None:
        if self.direction not in {"out", "in", "both"}:
            raise ValueError("unknown graph direction")
        if len(set(self.kinds)) != len(self.kinds):
            raise ValueError("relation kind filters must be unique")
        for value, field in (
            (self.max_depth, "max_depth"),
            (self.max_nodes, "max_nodes"),
            (self.max_edges, "max_edges"),
        ):
            if type(value) is not int:
                raise ValueError(f"{field} must be an integer")
        if not 0 <= self.max_depth <= HARD_MAX_DEPTH:
            raise ValueError("max_depth is out of range")
        if not 1 <= self.max_nodes <= HARD_MAX_NODES:
            raise ValueError("max_nodes is out of range")
        if not 1 <= self.max_edges <= HARD_MAX_EDGES:
            raise ValueError("max_edges is out of range")
        if self.max_degree is not None and (
            type(self.max_degree) is not int or not 1 <= self.max_degree <= HARD_MAX_EDGES
        ):
            raise ValueError("max_degree is out of range")
        if self.as_of is not None:
            TemporalContext(valid_from=self.as_of)
        if self.observed_by is not None:
            TemporalContext(observed_at=self.observed_by)
        if self.software_version is not None:
            software, version = self.software_version
            TemporalContext(software=software, version=version)

    @property
    def temporal_filter(self) -> Literal["unfiltered", "filtered"]:
        if self.as_of is None and self.observed_by is None and self.software_version is None:
            return "unfiltered"
        return "filtered"


@dataclass(frozen=True, slots=True)
class GraphNeighbor:
    relation_id: RelationId
    kind: RelationKind
    endpoint: Endpoint
    direction: StepDirection
    evidence_ids: tuple[EvidenceId, ...]


@dataclass(frozen=True, slots=True)
class NeighborPage:
    items: tuple[GraphNeighbor, ...]
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class ExpandedNode:
    endpoint: Endpoint
    depth: int
    relation_id: RelationId | None = None
    direction: StepDirection | None = None


@dataclass(frozen=True, slots=True)
class PathStep:
    relation_id: RelationId
    kind: RelationKind
    source: Endpoint
    target: Endpoint
    direction: StepDirection
    evidence_ids: tuple[EvidenceId, ...]


@dataclass(frozen=True, slots=True)
class PathResult:
    state: PathState
    steps: tuple[PathStep, ...] = ()
    scanned_edges: int = 0
    visited_nodes: int = 0
    partial: bool = False


@dataclass(frozen=True, slots=True)
class ExpansionPage:
    """Bounded expansion with explicit truncation information."""

    nodes: tuple[ExpandedNode, ...]
    edges_examined: int = 0
    partial: bool = False
    reason: str = "complete"

    def __post_init__(self) -> None:
        if self.edges_examined < 0:
            raise ValueError("expansion edge count must be nonnegative")
        if not self.reason.strip():
            raise ValueError("expansion reason is required")
        if self.partial and self.reason == "complete":
            raise ValueError("a partial expansion requires a truncation reason")


__all__ = [
    "DEFAULT_MAX_DEPTH",
    "DEFAULT_MAX_EDGES",
    "DEFAULT_MAX_NODES",
    "HARD_MAX_DEPTH",
    "HARD_MAX_EDGES",
    "HARD_MAX_NODES",
    "MAX_NEIGHBOR_OUTPUT",
    "PAIR_RANGE",
    "ExpandedNode",
    "ExpansionPage",
    "GraphDirection",
    "GraphNeighbor",
    "GraphQuery",
    "NeighborPage",
    "PathResult",
    "PathState",
    "PathStep",
    "StepDirection",
]
