"""Candidate-only external ranking seam.

An external ranker may reorder a bounded synthetic export, but a returned hint is not a
citation and cannot create trust, approval, a relation or a filesystem/network capability.
Only known opaque handles survive; unknown handles are ignored.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass

from knot_base.domain.identity import Revision
from knot_base.domain.results import Result, err, ok
from knot_base.domain.retrieval_index import (
    MAX_EXTERNAL_HINTS,
    ExternalCandidateHint,
    RetrievalExport,
)

MAX_EXPORT_TEXT = 16 * 1024


@dataclass(frozen=True, slots=True)
class GroundedHint:
    handle: str
    key: tuple[str, int, int]
    rank: int
    score: float | None = None


def export_handle(key: tuple[str, int, int]) -> str:
    material = f"{key[0]}\x1f{key[1]}\x1f{key[2]}".encode()
    return hashlib.sha256(b"knot-base:external-handle:v1\x00" + material).hexdigest()


def build_export(
    generation: str,
    revision: str,
    units: tuple[tuple[tuple[str, int, int], str], ...],
) -> RetrievalExport:
    return RetrievalExport(
        generation=generation,
        revision=Revision(revision),
        handles=tuple((export_handle(key), text[:MAX_EXPORT_TEXT]) for key, text in units),
    )


def ground_candidate_hints(
    hints: tuple[ExternalCandidateHint, ...],
    export: RetrievalExport,
    *,
    expected_generation: str,
    handle_keys: Mapping[str, tuple[str, int, int]],
) -> Result[tuple[GroundedHint, ...]]:
    if export.generation != expected_generation:
        return err("STALE_REVISION")
    if len(hints) > MAX_EXTERNAL_HINTS:
        return err("INVALID_ARGUMENT")
    exported = {handle for handle, _text in export.handles}
    if len(exported) != len(export.handles):
        return err("INVALID_ARGUMENT")
    ranks = [hint.rank for hint in hints]
    if len(ranks) != len(set(ranks)):
        return err("INVALID_ARGUMENT")
    grounded: list[GroundedHint] = []
    for hint in hints:
        if hint.handle not in exported:
            continue
        key = handle_keys.get(hint.handle)
        if key is None:
            continue
        grounded.append(GroundedHint(handle=hint.handle, key=key, rank=hint.rank, score=hint.score))
    return ok(tuple(sorted(grounded, key=lambda item: item.rank)))


__all__ = ["GroundedHint", "build_export", "export_handle", "ground_candidate_hints"]
