"""Bounded, deterministic in-memory typed knowledge graph.

Only confirmed typed relations enter adjacency. The adapter has no vault path, filesystem,
network or write capability; it is rebuilt from a validated snapshot. Traversal is bounded
by explicit node/edge/depth caps and returns only edges that exist in the snapshot.
"""

from __future__ import annotations

import heapq
import itertools
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass

from knot_base.domain.identity import Revision
from knot_base.domain.knowledge import (
    Claim,
    ClaimEndpoint,
    Endpoint,
    Relation,
    TemporalContext,
)
from knot_base.domain.knowledge_graph import (
    MAX_NEIGHBOR_OUTPUT,
    ExpandedNode,
    ExpansionPage,
    GraphNeighbor,
    GraphQuery,
    NeighborPage,
    PathResult,
    PathStep,
    StepDirection,
)
from knot_base.domain.results import Result, err, ok

_Key = tuple[str, str]


def _key(endpoint: Endpoint) -> _Key:
    return (endpoint.kind, endpoint.id.value)


@dataclass(frozen=True, slots=True)
class _Step:
    relation: Relation
    origin: Endpoint
    target: Endpoint
    direction: StepDirection


def _sort_key(step: _Step) -> tuple[str, str, str, str, str]:
    return (
        step.relation.kind,
        step.target.kind,
        step.target.id.value,
        step.relation.id.value,
        step.direction,
    )


def _time_ok(temporal: TemporalContext, query: GraphQuery) -> bool:
    if query.as_of is not None:
        point = TemporalContext(valid_from=query.as_of).validity()[0]
        start, end = temporal.validity()
        if point is None:
            return False
        if start is not None and point < start:
            return False
        if end is not None and point >= end:
            return False
    if query.observed_by is not None:
        limit = TemporalContext(observed_at=query.observed_by).observation_key()
        observed = temporal.observation_key()
        if observed is None or limit is None or observed > limit:
            return False
    if query.software_version is not None:
        software, version = query.software_version
        if temporal.software is not None and (temporal.software, temporal.version) != (software, version):
            return False
    return True


class InMemoryKnowledgeGraph:
    """Read-only graph over one validated snapshot revision."""

    def __init__(
        self,
        revision: Revision,
        relations: tuple[Relation, ...],
        *,
        claims: tuple[Claim, ...] = (),
        complete: bool = True,
    ) -> None:
        self._revision = revision
        self._complete = complete
        self._claims = {item.id.value: item for item in claims}
        self._out: dict[_Key, tuple[_Step, ...]] = {}
        self._in: dict[_Key, tuple[_Step, ...]] = {}
        self._build(relations)

    @property
    def revision(self) -> Revision:
        return self._revision

    def _build(self, relations: tuple[Relation, ...]) -> None:
        out: dict[_Key, list[_Step]] = {}
        inbound: dict[_Key, list[_Step]] = {}
        for relation in relations:
            forward = _Step(relation, relation.source, relation.target, "forward")
            reverse = _Step(relation, relation.target, relation.source, "reverse")
            out.setdefault(_key(relation.source), []).append(forward)
            inbound.setdefault(_key(relation.target), []).append(reverse)
            if relation.symmetric:
                out.setdefault(_key(relation.target), []).append(reverse)
                inbound.setdefault(_key(relation.source), []).append(forward)
        self._out = {key: tuple(sorted(value, key=_sort_key)) for key, value in out.items()}
        self._in = {key: tuple(sorted(value, key=_sort_key)) for key, value in inbound.items()}

    def _endpoint_ok(self, endpoint: Endpoint, query: GraphQuery) -> bool:
        if isinstance(endpoint, ClaimEndpoint):
            claim = self._claims.get(endpoint.id.value)
            if claim is None:
                return False
            return _time_ok(claim.temporal, query)
        return True

    def _eligible(self, step: _Step, query: GraphQuery) -> bool:
        if query.kinds and step.relation.kind not in query.kinds:
            return False
        if not _time_ok(step.relation.temporal, query):
            return False
        return self._endpoint_ok(step.origin, query) and self._endpoint_ok(step.target, query)

    def _adjacency(self, endpoint: Endpoint, query: GraphQuery) -> Iterator[_Step]:
        key = _key(endpoint)
        if query.direction == "out":
            return iter(self._out.get(key, ()))
        if query.direction == "in":
            return iter(self._in.get(key, ()))

        def merged() -> Iterator[_Step]:
            last: tuple[str, str, str, str, str] | None = None
            for step in heapq.merge(self._out.get(key, ()), self._in.get(key, ()), key=_sort_key):
                marker = _step_key(step)
                if marker == last:
                    continue
                last = marker
                yield step

        return merged()

    def _bounded_adjacency(self, endpoint: Endpoint, query: GraphQuery) -> tuple[tuple[_Step, ...], bool]:
        """Materialise at most ``max_degree`` steps without reading an entire hub."""

        if query.max_degree is None:
            return tuple(self._adjacency(endpoint, query)), False
        window = list(itertools.islice(self._adjacency(endpoint, query), query.max_degree + 1))
        return tuple(window[: query.max_degree]), len(window) > query.max_degree

    def _checked(self, query: GraphQuery) -> bool:
        return query.at == self._revision

    def neighbors(self, endpoint: Endpoint, query: GraphQuery) -> Result[NeighborPage]:
        if not self._checked(query):
            return err("STALE_REVISION")
        items: list[GraphNeighbor] = []
        truncated = False
        for step in self._adjacency(endpoint, query):
            if not self._eligible(step, query):
                continue
            if len(items) >= MAX_NEIGHBOR_OUTPUT:
                truncated = True
                break
            items.append(
                GraphNeighbor(
                    relation_id=step.relation.id,
                    kind=step.relation.kind,
                    endpoint=step.target,
                    direction=step.direction,
                    evidence_ids=step.relation.evidence_ids,
                )
            )
        return ok(NeighborPage(tuple(items), truncated))

    def expand(self, endpoint: Endpoint, query: GraphQuery) -> Result[tuple[ExpandedNode, ...]]:
        if not self._checked(query):
            return err("STALE_REVISION")
        if query.max_depth == 0:
            return ok((ExpandedNode(endpoint, 0),))
        visited: set[_Key] = {_key(endpoint)}
        nodes: list[ExpandedNode] = [ExpandedNode(endpoint, 0)]
        queue: deque[tuple[Endpoint, int]] = deque([(endpoint, 0)])
        scanned = 0
        while queue:
            current, depth = queue.popleft()
            if depth >= query.max_depth:
                continue
            for step in self._adjacency(current, query):
                if scanned >= query.max_edges:
                    return ok(tuple(nodes))
                scanned += 1
                if not self._eligible(step, query):
                    continue
                target_key = _key(step.target)
                if target_key in visited:
                    continue
                if len(visited) >= query.max_nodes:
                    return ok(tuple(nodes))
                visited.add(target_key)
                nodes.append(ExpandedNode(step.target, depth + 1, step.relation.id, step.direction))
                queue.append((step.target, depth + 1))
        return ok(tuple(nodes))

    def path(self, source: Endpoint, target: Endpoint, query: GraphQuery) -> Result[PathResult]:
        if not self._checked(query):
            return err("STALE_REVISION")
        source_key = _key(source)
        target_key = _key(target)
        if source_key == target_key:
            return ok(PathResult("found", (), 0, 1))
        visited: set[_Key] = {source_key}
        predecessor: dict[_Key, tuple[Endpoint, _Step]] = {}
        queue: deque[tuple[Endpoint, int]] = deque([(source, 0)])
        scanned = 0
        cutoff = False
        while queue:
            current, depth = queue.popleft()
            for step in self._adjacency(current, query):
                if scanned >= query.max_edges:
                    cutoff = True
                    break
                scanned += 1
                if depth >= query.max_depth:
                    if self._eligible(step, query) and _key(step.target) not in visited:
                        cutoff = True
                    continue
                if not self._eligible(step, query):
                    continue
                step_key = _key(step.target)
                if step_key == target_key:
                    if len(visited) >= query.max_nodes:
                        cutoff = True
                        continue
                    predecessor[step_key] = (current, step)
                    return ok(PathResult("found", self._reconstruct(predecessor, step_key), scanned, len(visited) + 1))
                if step_key in visited:
                    continue
                if len(visited) >= query.max_nodes:
                    cutoff = True
                    continue
                visited.add(step_key)
                predecessor[step_key] = (current, step)
                queue.append((step.target, depth + 1))
            if cutoff and scanned >= query.max_edges:
                break
        if cutoff:
            return ok(PathResult("budget_exhausted", (), scanned, len(visited), partial=True))
        if not self._complete:
            return ok(PathResult("incomplete_snapshot", (), scanned, len(visited), partial=True))
        return ok(PathResult("no_path", (), scanned, len(visited)))

    def expand_bounded(
        self,
        endpoint: Endpoint,
        query: GraphQuery,
        *,
        visited: set[_Key] | None = None,
        edges_examined: int = 0,
    ) -> Result[ExpansionPage]:
        """Bounded BFS that exposes truncation instead of a silent prefix.

        ``visited`` and ``edges_examined`` let a caller share one node/edge budget across
        several seed roots. The returned page reports only the edges scanned by this call.
        """

        if not self._checked(query):
            return err("STALE_REVISION")
        if type(edges_examined) is not int or edges_examined < 0:
            return err("INVALID_ARGUMENT")
        shared = visited if visited is not None else set()
        start_edges = edges_examined
        seed_key = _key(endpoint)
        if seed_key not in shared:
            if len(shared) >= query.max_nodes:
                return ok(ExpansionPage((), 0, True, "node_budget"))
            shared.add(seed_key)
        if query.max_depth == 0:
            return ok(ExpansionPage((ExpandedNode(endpoint, 0),), 0, False, "complete"))
        nodes: list[ExpandedNode] = [ExpandedNode(endpoint, 0)]
        queue: deque[tuple[Endpoint, int]] = deque([(endpoint, 0)])
        scanned = edges_examined
        partial = False
        while queue:
            current, depth = queue.popleft()
            if depth >= query.max_depth:
                continue
            adjacency, truncated = self._bounded_adjacency(current, query)
            if truncated:
                partial = True
            for step in adjacency:
                if scanned >= query.max_edges:
                    return ok(ExpansionPage(tuple(nodes), scanned - start_edges, True, "edge_budget"))
                scanned += 1
                if not self._eligible(step, query):
                    continue
                target_key = _key(step.target)
                if target_key in shared:
                    continue
                if len(shared) >= query.max_nodes:
                    return ok(ExpansionPage(tuple(nodes), scanned - start_edges, True, "node_budget"))
                shared.add(target_key)
                nodes.append(ExpandedNode(step.target, depth + 1, step.relation.id, step.direction))
                queue.append((step.target, depth + 1))
        if partial:
            return ok(ExpansionPage(tuple(nodes), scanned - start_edges, True, "degree_budget"))
        return ok(ExpansionPage(tuple(nodes), scanned - start_edges, False, "complete"))

    def _reconstruct(self, predecessor: dict[_Key, tuple[Endpoint, _Step]], final: _Key) -> tuple[PathStep, ...]:
        steps: list[PathStep] = []
        current = final
        while current in predecessor:
            origin, step = predecessor[current]
            steps.append(
                PathStep(
                    relation_id=step.relation.id,
                    kind=step.relation.kind,
                    source=origin,
                    target=step.target,
                    direction=step.direction,
                    evidence_ids=step.relation.evidence_ids,
                )
            )
            current = _key(origin)
        steps.reverse()
        return tuple(steps)


def _step_key(step: _Step) -> tuple[str, str, str, str, str]:
    return (
        step.relation.id.value,
        step.origin.kind,
        step.origin.id.value,
        step.target.kind,
        step.target.id.value,
    )


__all__ = ["InMemoryKnowledgeGraph"]
