"""Resumable compiler checkpoints, content-addressed blobs and UUID allocation.

Every key is derived from validated input identities, versions and hashes. A corrupt or
ambiguous object is a miss for rebuildable checkpoints and an error for published draft
data; nothing here can write canonical vault content.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass

from knot_base.domain.compilation import (
    COMPILATION_SCHEMA_VERSION,
    CompilationCheckpoint,
    CompilationSnapshot,
    SnapshotKey,
    TopicDecision,
    digest_payload,
    proposal_id_for,
)
from knot_base.domain.identity import BlobKey, CacheKey, ContentHash, NoteId, ProposalId
from knot_base.domain.records import BlobRef
from knot_base.domain.results import Err, Result, err, ok
from knot_base.ports import CompilerArtifactStore, DerivedArtifactReader

MAX_CHECKPOINT_BYTES = 1024 * 1024
MAX_RUN_STAGED_BYTES = 64 * 1024 * 1024
_FORBIDDEN_PAYLOAD_KEYS = frozenset(
    {"prompt", "secret", "secrets", "authorization", "credential", "credentials", "api_key", "token"}
)
_STAGE_NAME = frozenset({"freeze", "topics", "retrieval", "decisions", "inference", "render", "lineage", "draft"})


@dataclass(frozen=True, slots=True)
class CompilerCacheUsage:
    staged_bytes: int = 0
    blob_reads: int = 0
    blob_writes: int = 0
    checkpoint_hits: int = 0
    checkpoint_misses: int = 0


def _payload_is_safe(value: object, depth: int = 0) -> bool:
    if depth > 32:
        return False
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or key.lower() in _FORBIDDEN_PAYLOAD_KEYS:
                return False
            if not _payload_is_safe(item, depth + 1):
                return False
        return True
    if isinstance(value, (list, tuple)):
        return all(_payload_is_safe(item, depth + 1) for item in value)
    return isinstance(value, (str, int, float, bool, type(None)))


def stage_key(
    snapshot: CompilationSnapshot,
    stage: str,
    *,
    element_ordinals: tuple[int, ...] | None = None,
    extra: object = None,
) -> ContentHash:
    if stage not in _STAGE_NAME:
        raise ValueError("unknown compiler stage")
    ordinals = tuple(range(len(snapshot.elements))) if element_ordinals is None else element_ordinals
    payload = {
        "stage": stage,
        "snapshot": str(snapshot.key),
        "elements": [
            [
                snapshot.element(ordinal).parent_ordinal,
                snapshot.element(ordinal).kind,
                snapshot.element(ordinal).span.start_byte,
                snapshot.element(ordinal).span.end_byte,
                snapshot.element(ordinal).element_hash.value,
            ]
            for ordinal in ordinals
        ],
        "assets": [
            [asset.path.value, asset.content_hash.value if asset.content_hash else None, asset.size]
            for asset in snapshot.assets
        ],
        "parser": snapshot.parser_version,
        "importer": snapshot.importer_version,
        "extra": extra,
    }
    return digest_payload(b"knot-base:compiler-stage-key:v1\x00", payload)


def decisions_to_payload(decisions: tuple[TopicDecision, ...]) -> list[dict[str, object]]:
    """Serialize pure decisions for a rebuildable, evidence-bound checkpoint."""

    return [
        {
            "action": decision.action,
            "topic_key": decision.topic_key,
            "subject_key": decision.subject_key,
            "reason": decision.reason,
            "source_ordinals": list(decision.source_ordinals),
            "evidence_ids": list(decision.evidence_ids),
            "target_note_id": str(decision.target_note_id) if decision.target_note_id is not None else None,
            "target_slot": decision.target_slot,
            "origin": decision.origin,
            "explicit": decision.explicit,
            "status": decision.status,
            "comparator": decision.comparator,
            "temporal": decision.temporal,
        }
        for decision in decisions
    ]


def decisions_from_payload(value: object) -> Result[tuple[TopicDecision, ...]]:
    if not isinstance(value, list):
        return err("IO_FAILURE")
    decisions: list[TopicDecision] = []
    for item in value:
        if not isinstance(item, dict):
            return err("IO_FAILURE")
        try:
            action = item["action"]
            topic_key = item["topic_key"]
            subject_key = item["subject_key"]
            reason = item["reason"]
            ordinals = item["source_ordinals"]
            evidence = item["evidence_ids"]
            target = item["target_note_id"]
            slot = item["target_slot"]
            origin = item["origin"]
            explicit = item["explicit"]
            status = item["status"]
            comparator = item["comparator"]
            temporal = item["temporal"]
            if (
                not isinstance(action, str)
                or not isinstance(topic_key, str)
                or not isinstance(subject_key, str)
                or not isinstance(reason, str)
                or not isinstance(ordinals, list)
                or not all(type(ordinal) is int for ordinal in ordinals)
                or not isinstance(evidence, list)
                or not all(isinstance(key, str) for key in evidence)
                or (target is not None and not isinstance(target, str))
                or (slot is not None and not isinstance(slot, str))
                or not isinstance(origin, str)
                or type(explicit) is not bool
                or not isinstance(status, str)
                or (comparator is not None and not isinstance(comparator, str))
                or (temporal is not None and not isinstance(temporal, str))
            ):
                return err("IO_FAILURE")
            decisions.append(
                TopicDecision(
                    action=action,  # type: ignore[arg-type]
                    topic_key=topic_key,
                    subject_key=subject_key,
                    reason=reason,
                    source_ordinals=tuple(ordinals),
                    evidence_ids=tuple(evidence),
                    target_note_id=NoteId.parse(target) if target is not None else None,
                    target_slot=slot,
                    origin=origin,  # type: ignore[arg-type]
                    explicit=explicit,
                    status=status,  # type: ignore[arg-type]
                    comparator=comparator,
                    temporal=temporal,
                )
            )
        except (KeyError, TypeError, ValueError):
            return err("IO_FAILURE")
    return ok(tuple(decisions))


def _checkpoint_key(key: ContentHash) -> CacheKey:
    return CacheKey(f"compiler/stage/{key.value}")


def _blob_key(key: ContentHash) -> CacheKey:
    return CacheKey(f"compiler/blob/{key.value}")


def _validate_checkpoint(payload: dict[str, object], expected: ContentHash) -> Result[CompilationCheckpoint]:
    try:
        if payload.get("schema_version") != COMPILATION_SCHEMA_VERSION:
            return err("IO_FAILURE")
        stage = payload.get("stage")
        snapshot_key = payload.get("snapshot_key")
        digest = payload.get("digest")
        body = payload.get("payload")
        lookup_key = payload.get("key")
        if (
            not isinstance(stage, str)
            or not isinstance(snapshot_key, str)
            or not isinstance(digest, str)
            or lookup_key != expected.value
        ):
            return err("IO_FAILURE")
        if not isinstance(body, dict) or not _payload_is_safe(body):
            return err("IO_FAILURE")
        expected_digest = digest_payload(
            b"knot-base:compiler-checkpoint:v1\x00",
            {"stage": stage, "snapshot": snapshot_key, "payload": body},
        )
        if expected_digest.value != digest:
            return err("IO_FAILURE")
        return ok(
            CompilationCheckpoint(
                schema_version=COMPILATION_SCHEMA_VERSION,
                stage=stage,
                snapshot_key=SnapshotKey(ContentHash(snapshot_key)),
                payload=body,
                digest=expected_digest,
            )
        )
    except (TypeError, ValueError):
        return err("IO_FAILURE")


class CompilerCache:
    """Typed compiler persistence over one owner-private derived store."""

    def __init__(
        self,
        store: CompilerArtifactStore | None,
        reader: DerivedArtifactReader,
        *,
        max_run_staged_bytes: int = MAX_RUN_STAGED_BYTES,
    ) -> None:
        if max_run_staged_bytes <= 0 or max_run_staged_bytes > MAX_RUN_STAGED_BYTES:
            raise ValueError("compiler staging cap is out of range")
        self._store = store
        self._reader = reader
        self._max_run_staged_bytes = max_run_staged_bytes
        self._staged_bytes = 0
        self._blob_reads = 0
        self._blob_writes = 0
        self._checkpoint_hits = 0
        self._checkpoint_misses = 0

    @property
    def usage(self) -> CompilerCacheUsage:
        return CompilerCacheUsage(
            staged_bytes=self._staged_bytes,
            blob_reads=self._blob_reads,
            blob_writes=self._blob_writes,
            checkpoint_hits=self._checkpoint_hits,
            checkpoint_misses=self._checkpoint_misses,
        )

    def load_checkpoint(self, key: ContentHash) -> Result[CompilationCheckpoint | None]:
        payload = self._reader.read_json(_checkpoint_key(key), MAX_CHECKPOINT_BYTES)
        if isinstance(payload, Err):
            if payload.error.code in {"NOT_FOUND", "INVALID_ARGUMENT"}:
                self._checkpoint_misses += 1
                return ok(None)
            return payload
        if payload.value is None:
            self._checkpoint_misses += 1
            return ok(None)
        validated = _validate_checkpoint(payload.value, key)
        if isinstance(validated, Err):
            self._checkpoint_misses += 1
            return ok(None)
        self._checkpoint_hits += 1
        return validated

    def store_checkpoint(
        self,
        key: ContentHash,
        stage: str,
        snapshot_key: SnapshotKey,
        body: dict[str, object],
    ) -> Result[CompilationCheckpoint]:
        if stage not in _STAGE_NAME or not _payload_is_safe(body):
            return err("INVALID_ARGUMENT")
        if self._store is None:
            return err("UNAVAILABLE")
        digest = digest_payload(
            b"knot-base:compiler-checkpoint:v1\x00",
            {"stage": stage, "snapshot": str(snapshot_key), "payload": body},
        )
        payload = {
            "schema_version": COMPILATION_SCHEMA_VERSION,
            "stage": stage,
            "snapshot_key": str(snapshot_key),
            "key": key.value,
            "digest": digest.value,
            "payload": body,
        }
        written = self._store.write_json(_checkpoint_key(key), payload, max_bytes=MAX_CHECKPOINT_BYTES)
        if isinstance(written, Err):
            return written
        return ok(
            CompilationCheckpoint(
                COMPILATION_SCHEMA_VERSION,
                stage,
                snapshot_key,
                body,
                digest,
            )
        )

    def write_blob(self, content: bytes) -> Result[BlobRef]:
        if len(content) > MAX_RUN_STAGED_BYTES:
            return err("INVALID_ARGUMENT")
        content_hash = ContentHash.of_bytes(content)
        existing = self._reader.read_bytes(_blob_key(content_hash), len(content) + 1)
        if isinstance(existing, Err):
            return existing
        if existing.value is not None:
            if existing.value != content:
                return err("IO_FAILURE")
            return ok(BlobRef(BlobKey(f"compiler/blob/{content_hash.value}"), content_hash, len(content)))
        if self._staged_bytes + len(content) > self._max_run_staged_bytes:
            return err("INVALID_ARGUMENT")
        if self._store is None:
            return err("UNAVAILABLE")
        written = self._store.write_bytes(_blob_key(content_hash), content)
        if isinstance(written, Err):
            return written
        self._staged_bytes += len(content)
        self._blob_writes += 1
        return ok(BlobRef(BlobKey(f"compiler/blob/{content_hash.value}"), content_hash, len(content)))

    def read_blob(self, ref: BlobRef, *, limit: int = MAX_RUN_STAGED_BYTES) -> Result[bytes]:
        if str(ref.key) != str(_blob_key(ref.content_hash)):
            return err("INVALID_ARGUMENT")
        content = self._reader.read_bytes(_blob_key(ref.content_hash), min(limit, ref.size + 1))
        if isinstance(content, Err):
            return content
        if content.value is None:
            return err("NOT_FOUND")
        if len(content.value) != ref.size or ContentHash.of_bytes(content.value) != ref.content_hash:
            return err("IO_FAILURE")
        self._blob_reads += 1
        return ok(content.value)

    def allocate_note_id(
        self,
        *,
        checkout: str,
        subject_ref: str,
        slot: str,
        factory: Callable[[], NoteId],
    ) -> Result[NoteId]:
        if not checkout or not subject_ref or not slot.strip():
            return err("INVALID_ARGUMENT")
        if self._store is None:
            return err("UNAVAILABLE")
        slot_digest = hashlib.sha256(
            b"knot-base:compiler-slot:v1\x00" + f"{checkout}\x00{subject_ref}\x00{slot}".encode()
        ).hexdigest()
        base = CacheKey(f"compiler/ledger/{checkout}/{slot_digest}")
        lock_key = CacheKey(f"{base}/lock")
        value_key = CacheKey(f"{base}/value")
        try:
            with self._store.advisory_lock(lock_key):
                existing = self._reader.read_json(value_key, 4096)
                if isinstance(existing, Err):
                    return existing
                if existing.value is not None:
                    raw = existing.value.get("note_id")
                    if not isinstance(raw, str):
                        return err("IO_FAILURE")
                    try:
                        return ok(NoteId.parse(raw))
                    except ValueError:
                        return err("IO_FAILURE")
                note_id = factory()
                written = self._store.write_json(value_key, {"note_id": str(note_id)}, max_bytes=4096)
                if isinstance(written, Err):
                    return written
                return ok(note_id)
        except BlockingIOError:
            return err("BUSY")
        except (OSError, ValueError):
            return err("IO_FAILURE")

    def lock(self, key: CacheKey) -> AbstractContextManager[None]:
        if self._store is None:
            raise OSError("compiler cache is read-only")
        return self._store.advisory_lock(key)

    def write_pointer(self, key: CacheKey, payload: dict[str, object]) -> Result[None]:
        if self._store is None:
            return err("UNAVAILABLE")
        return self._store.write_json(key, payload, max_bytes=MAX_CHECKPOINT_BYTES)

    def read_pointer(self, key: CacheKey) -> Result[dict[str, object] | None]:
        return self._reader.read_json(key, MAX_CHECKPOINT_BYTES)

    def write_json(self, key: CacheKey, payload: dict[str, object], *, max_bytes: int) -> Result[None]:
        if max_bytes <= 0:
            return err("INVALID_ARGUMENT")
        if self._store is None:
            return err("UNAVAILABLE")
        return self._store.write_json(key, payload, max_bytes=max_bytes)

    def read_json(self, key: CacheKey, *, limit: int) -> Result[dict[str, object] | None]:
        if limit <= 0:
            return err("INVALID_ARGUMENT")
        return self._reader.read_json(key, limit)

    def stable_proposal_id(self, snapshot: CompilationSnapshot) -> ProposalId:
        return proposal_id_for(snapshot.key)


def checkpoint_payload_digest(stage: str, snapshot_key: SnapshotKey, payload: dict[str, object]) -> ContentHash:
    return digest_payload(
        b"knot-base:compiler-checkpoint:v1\x00",
        {"stage": stage, "snapshot": str(snapshot_key), "payload": payload},
    )


__all__ = [
    "MAX_CHECKPOINT_BYTES",
    "MAX_RUN_STAGED_BYTES",
    "CompilerCache",
    "CompilerCacheUsage",
    "checkpoint_payload_digest",
    "decisions_from_payload",
    "decisions_to_payload",
    "stage_key",
]
