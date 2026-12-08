"""Explicit, read-only computation of portable cache artifacts."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Protocol

from knot_base.application.retrieval_snapshot import RetrievalSnapshot
from knot_base.domain.identity import ContentHash, NoteId
from knot_base.domain.portable_cache import AssetFingerprint, PortableCacheInputsV1
from knot_base.domain.records import BlobRef
from knot_base.domain.results import Err, Ok, Result, err, ok

PORTABLE_STATS_SCHEMA_VERSION = 1
PORTABLE_STATS_ARTIFACT = "protected-block-stats-v1"


class TypedCacheWriter(Protocol):
    def put_typed(self, inputs: PortableCacheInputsV1, payload: bytes) -> Result[BlobRef]: ...


class TypedCacheReader(Protocol):
    def get_typed(self, inputs: PortableCacheInputsV1) -> Result[bytes | None]: ...


@dataclass(frozen=True, slots=True)
class ProtectedBlockStats:
    counts: tuple[tuple[str, int], ...]
    bytes_by_kind: tuple[tuple[str, int], ...]
    complete: bool

    def payload(self) -> dict[str, object]:
        return {
            "schema_version": PORTABLE_STATS_SCHEMA_VERSION,
            "artifact": PORTABLE_STATS_ARTIFACT,
            "counts": dict(self.counts),
            "bytes": dict(self.bytes_by_kind),
            "complete": self.complete,
        }

    def encode(self) -> bytes:
        return json.dumps(
            self.payload(), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode("utf-8")


def protected_block_stats(view: RetrievalSnapshot, note_id: NoteId) -> Result[ProtectedBlockStats]:
    tree = view.tree(note_id)
    if tree is None:
        return err("NOT_FOUND")
    counts: dict[str, int] = {}
    totals: dict[str, int] = {}
    for node in tree.nodes:
        if node.block_kind is None:
            continue
        counts[node.block_kind] = counts.get(node.block_kind, 0) + 1
        totals[node.block_kind] = totals.get(node.block_kind, 0) + (node.span.end_byte - node.span.start_byte)
    meta = view.meta(note_id)
    return ok(
        ProtectedBlockStats(
            counts=tuple(sorted(counts.items())),
            bytes_by_kind=tuple(sorted(totals.items())),
            complete=meta is not None and tree.raw_hash == meta.raw_hash,
        )
    )


def cache_inputs(
    view: RetrievalSnapshot,
    note_id: NoteId,
    *,
    scope_id: str,
    include_obsidian: bool = False,
) -> Result[PortableCacheInputsV1]:
    note = view.note(note_id)
    tree = view.tree(note_id)
    raw = view.raw(note_id)
    if note is None or tree is None or raw is None:
        return err("NOT_FOUND")
    source_hash = ContentHash.of_bytes(raw)
    if source_hash != note.snapshot_hash:
        return err("STALE_REVISION")
    assets: list[AssetFingerprint] = []
    asset_hashes = dict(view.knowledge.asset_hashes)
    for asset in tree.asset_hashes:
        digest = asset_hashes.get(asset.path, asset.content_hash)
        assets.append(
            AssetFingerprint(
                path_hash=hashlib.sha256(asset.path.value.encode("utf-8")).hexdigest(),
                content_sha256=digest.value,
            )
        )
    try:
        inputs = PortableCacheInputsV1(
            source_hash=source_hash.value,
            assets=tuple(sorted(assets, key=lambda item: (item.path_hash, item.content_sha256))),
            parser_version=tree.parser_version,
            settings=tuple(
                sorted(
                    (
                        ("dense", "off"),
                        ("graph", "off"),
                        ("include_obsidian", "true" if include_obsidian else "false"),
                        ("tokenizer", "unicode61"),
                    )
                )
            ),
            scope_id=scope_id,
        )
    except ValueError:
        return err("INVALID_ARGUMENT")
    return ok(inputs)


def decode_protected_stats(payload: bytes) -> Result[ProtectedBlockStats]:
    try:
        decoded = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return err("CACHE_CORRUPT")
    if not isinstance(decoded, dict):
        return err("CACHE_CORRUPT")
    expected = {"schema_version", "artifact", "counts", "bytes", "complete"}
    if set(decoded) != expected:
        return err("CACHE_CORRUPT")
    if decoded["schema_version"] != PORTABLE_STATS_SCHEMA_VERSION or decoded["artifact"] != PORTABLE_STATS_ARTIFACT:
        return err("CACHE_CORRUPT")
    if not isinstance(decoded["complete"], bool):
        return err("CACHE_CORRUPT")
    counts: dict[str, int] = {}
    totals: dict[str, int] = {}
    for name, target in (("counts", counts), ("bytes", totals)):
        raw = decoded[name]
        if not isinstance(raw, dict):
            return err("CACHE_CORRUPT")
        for key, value in raw.items():
            if (
                not isinstance(key, str)
                or not key
                or not isinstance(value, int)
                or isinstance(value, bool)
                or value < 0
            ):
                return err("CACHE_CORRUPT")
            target[key] = value
    return ok(
        ProtectedBlockStats(
            counts=tuple(sorted(counts.items())),
            bytes_by_kind=tuple(sorted(totals.items())),
            complete=decoded["complete"],
        )
    )


def read_protected_stats(
    cache: TypedCacheReader | None,
    view: RetrievalSnapshot,
    note_id: NoteId,
    *,
    scope_id: str,
    include_obsidian: bool,
) -> Result[tuple[ProtectedBlockStats, str]]:
    """Read optional coverage from the cache or compute it locally.

    A disabled, missing, mismatched or corrupt cache never fails the caller: the
    result falls back to deterministic local computation and reports why. A valid
    hit skips local statistics work entirely.
    """

    def local(state: str) -> Result[tuple[ProtectedBlockStats, str]]:
        computed = protected_block_stats(view, note_id)
        return ok((computed.value, state)) if isinstance(computed, Ok) else computed

    if cache is None:
        return local("disabled")
    inputs = cache_inputs(view, note_id, scope_id=scope_id, include_obsidian=include_obsidian)
    if isinstance(inputs, Err):
        return local("fallback")
    stored = cache.get_typed(inputs.value)
    if isinstance(stored, Err):
        return local("fallback")
    if stored.value is None:
        return local("miss")
    decoded = decode_protected_stats(stored.value)
    if isinstance(decoded, Err):
        return local("fallback")
    return ok((decoded.value, "hit"))


def populate_protected_stats(
    cache: TypedCacheWriter,
    view: RetrievalSnapshot,
    note_id: NoteId,
    *,
    scope_id: str,
    include_obsidian: bool,
) -> Result[tuple[str, str]]:
    inputs = cache_inputs(
        view,
        note_id,
        scope_id=scope_id,
        include_obsidian=include_obsidian,
    )
    if isinstance(inputs, Err):
        return inputs
    stats = protected_block_stats(view, note_id)
    if isinstance(stats, Err):
        return stats
    payload = stats.value.encode()
    if len(payload) > 16 * 1024:
        return err("INVALID_ARGUMENT")
    stored = cache.put_typed(inputs.value, payload)
    if isinstance(stored, Err):
        return stored
    return ok((str(inputs.value.key()), stored.value.content_hash.value))


def referenced_keys(
    view: RetrievalSnapshot,
    *,
    scope_id: str,
    include_obsidian: bool,
) -> frozenset[str]:
    keys: set[str] = set()
    for note in view.notes:
        inputs = cache_inputs(
            view,
            note.note_id,
            scope_id=scope_id,
            include_obsidian=include_obsidian,
        )
        if isinstance(inputs, Ok):
            keys.add(str(inputs.value.key()))
    return frozenset(keys)


__all__ = [
    "PORTABLE_STATS_ARTIFACT",
    "PORTABLE_STATS_SCHEMA_VERSION",
    "ProtectedBlockStats",
    "cache_inputs",
    "populate_protected_stats",
    "protected_block_stats",
    "referenced_keys",
]
