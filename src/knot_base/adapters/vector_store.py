"""Bounded, hash-keyed local vector store.

Vectors are derived, rebuildable data keyed by exact leaf bytes, model input hash, parser
and segmentation versions, dense variant and model/runtime metadata. The manifest is
published atomically only after every object is complete; a stale generation, wrong
variant, corrupt object or incomplete set makes the whole dense request fall back to the
vectorless baseline. Nothing here can write a vault.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import stat
import struct
from dataclasses import dataclass
from pathlib import Path

from knot_base.domain.identity import ContentHash, NoteId, Revision, StructuralNodeId
from knot_base.domain.records import EmbeddingModelInfo
from knot_base.domain.results import Result, err, ok
from knot_base.domain.retrieval_index import (
    MAX_DENSE_VECTORS,
    DenseCandidate,
)
from knot_base.domain.structure import SourceSpan

VECTOR_SCHEMA_VERSION = 1
MAX_VECTOR_BYTES = 384 * 4
MAX_MANIFEST_BYTES = 64 * 1024 * 1024
_VARIANTS = frozenset({"raw-leaf-v1", "heading-leaf-v1"})


@dataclass(frozen=True, slots=True)
class VectorRecord:
    key: str
    note_id: NoteId
    node_id: StructuralNodeId
    span: SourceSpan
    input_hash: ContentHash
    values: tuple[float, ...]

    def __post_init__(self) -> None:
        if not self.key or len(self.key) != 64 or any(char not in "0123456789abcdef" for char in self.key):
            raise ValueError("vector key must be lowercase sha256")
        if not self.values:
            raise ValueError("vector values are required")
        if not all(math.isfinite(value) for value in self.values):
            raise ValueError("vector values must be finite")


@dataclass(frozen=True, slots=True)
class VectorManifest:
    generation: str
    revision: Revision
    profile_digest: str
    variant: str
    model: EmbeddingModelInfo
    records: tuple[VectorRecord, ...]

    def __post_init__(self) -> None:
        if not self.generation or not self.revision:
            raise ValueError("vector manifest requires generation and revision")
        if not self.profile_digest or len(self.profile_digest) != 64:
            raise ValueError("vector manifest requires a profile digest")
        if self.variant not in _VARIANTS:
            raise ValueError("unknown dense variant")
        if len(self.records) > MAX_DENSE_VECTORS:
            raise ValueError("vector manifest is too large")
        if len({record.key for record in self.records}) != len(self.records):
            raise ValueError("vector keys must be unique")
        dimensions = {len(record.values) for record in self.records}
        if dimensions and dimensions != {self.model.dimensions}:
            raise ValueError("vector dimensions disagree with the model")


def vector_key(*, input_hash: ContentHash, variant: str, profile_digest: str, span: SourceSpan) -> str:
    payload = "\x1f".join(
        (
            input_hash.value,
            variant,
            profile_digest,
            str(span.start_byte),
            str(span.end_byte),
        )
    )
    return hashlib.sha256(b"knot-base:vector-key:v1\x00" + payload.encode("utf-8")).hexdigest()


def _encode(values: tuple[float, ...]) -> tuple[str, str]:
    payload = struct.pack(f"<{len(values)}f", *values)
    return base64.b64encode(payload).decode("ascii"), hashlib.sha256(payload).hexdigest()


def _decode(payload: str, digest: str, dimensions: int) -> tuple[float, ...] | None:
    try:
        raw = base64.b64decode(payload.encode("ascii"), validate=True)
    except (ValueError, TypeError):
        return None
    if hashlib.sha256(raw).hexdigest() != digest:
        return None
    if len(raw) != dimensions * 4:
        return None
    values = struct.unpack(f"<{dimensions}f", raw)
    if not all(math.isfinite(value) for value in values):
        return None
    return tuple(float(value) for value in values)


def _norm(values: tuple[float, ...]) -> float:
    return math.sqrt(sum(value * value for value in values))


@dataclass(frozen=True, slots=True)
class VectorIndex:
    manifest: VectorManifest

    def search(self, query: tuple[float, ...], limit: int) -> Result[tuple[DenseCandidate, ...]]:
        if type(limit) is not int or not 1 <= limit <= 100:
            return err("INVALID_ARGUMENT")
        if len(query) != self.manifest.model.dimensions or not all(math.isfinite(value) for value in query):
            return err("INVALID_ARGUMENT")
        query_norm = _norm(query)
        if query_norm <= 0:
            return err("INVALID_ARGUMENT")
        scored: list[tuple[float, VectorRecord]] = []
        for record in self.manifest.records:
            norm = _norm(record.values)
            if norm <= 0:
                return err("IO_FAILURE")
            score = sum(left * right for left, right in zip(query, record.values, strict=True)) / (query_norm * norm)
            scored.append((score, record))
        scored.sort(key=lambda item: (-item[0], item[1].note_id.value, item[1].span.start_byte, item[1].span.end_byte))
        return ok(
            tuple(
                DenseCandidate(
                    note_id=record.note_id,
                    note_hash=record.input_hash,
                    node_id=record.node_id,
                    span=record.span,
                    score=score,
                )
                for score, record in scored[:limit]
            )
        )


class FileVectorStore:
    """Owner-private vector manifests under an XDG data root."""

    def __init__(self, root: Path) -> None:
        self._root = root / "vectors"

    def _path(self, profile_digest: str, variant: str, generation: str) -> Path:
        return self._root / profile_digest / variant / f"{generation}.json"

    def _ensure(self, directory: Path) -> None:
        try:
            metadata = os.lstat(directory)
        except FileNotFoundError:
            directory.mkdir(parents=True, mode=0o700)
            metadata = os.lstat(directory)
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("vector directory must be real")
        if metadata.st_uid != os.getuid():
            raise ValueError("vector directory must be owned by the current user")
        if metadata.st_mode & 0o077:
            directory.chmod(0o700)

    def publish(self, manifest: VectorManifest) -> Result[None]:
        payload = {
            "schema_version": VECTOR_SCHEMA_VERSION,
            "generation": manifest.generation,
            "revision": manifest.revision,
            "profile_digest": manifest.profile_digest,
            "variant": manifest.variant,
            "model": {
                "model_id": manifest.model.model_id,
                "model_version": manifest.model.model_version,
                "dimensions": manifest.model.dimensions,
                "pooling": manifest.model.pooling,
                "runtime": manifest.model.runtime,
                "license_id": manifest.model.license_id,
                "max_input_tokens": manifest.model.max_input_tokens,
            },
            "records": [
                {
                    "key": record.key,
                    "note_id": record.note_id.value,
                    "node_id": str(record.node_id),
                    "start_byte": record.span.start_byte,
                    "end_byte": record.span.end_byte,
                    "start_line": record.span.start_line,
                    "end_line": record.span.end_line,
                    "start_column": record.span.start_column,
                    "end_column": record.span.end_column,
                    "input_hash": record.input_hash.value,
                    "dimensions": len(record.values),
                    **_encode_payload(record.values),
                }
                for record in manifest.records
            ],
        }
        try:
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError):
            return err("INVALID_ARGUMENT")
        if len(encoded) > MAX_MANIFEST_BYTES:
            return err("INVALID_ARGUMENT")
        path = self._path(manifest.profile_digest, manifest.variant, manifest.generation)
        try:
            self._ensure(path.parent)
            temporary = path.with_name(f".tmp-{os.getpid()}-{path.name}")
            descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            try:
                written = 0
                while written < len(encoded):
                    written += os.write(descriptor, encoded[written:])
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            temporary.replace(path)
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except (OSError, ValueError):
            return err("IO_FAILURE")
        return ok(None)

    def load(self, generation: str, profile_digest: str, variant: str) -> Result[VectorIndex]:
        if variant not in _VARIANTS or not generation or len(profile_digest) != 64:
            return err("INVALID_ARGUMENT")
        path = self._path(profile_digest, variant, generation)
        try:
            metadata = os.lstat(path)
        except FileNotFoundError:
            return err("NOT_FOUND")
        except OSError:
            return err("IO_FAILURE")
        if (
            stat.S_ISLNK(metadata.st_mode)
            or not stat.S_ISREG(metadata.st_mode)
            or metadata.st_size > MAX_MANIFEST_BYTES
        ):
            return err("IO_FAILURE")
        try:
            raw = path.read_bytes()
            payload = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return err("IO_FAILURE")
        if not isinstance(payload, dict) or payload.get("schema_version") != VECTOR_SCHEMA_VERSION:
            return err("IO_FAILURE")
        if payload.get("generation") != generation or payload.get("variant") != variant:
            return err("IO_FAILURE")
        if payload.get("profile_digest") != profile_digest:
            return err("IO_FAILURE")
        try:
            model_payload = payload["model"]
            model = EmbeddingModelInfo(
                model_id=str(model_payload["model_id"]),
                model_version=str(model_payload["model_version"]),
                dimensions=int(model_payload["dimensions"]),
                pooling=model_payload["pooling"],
                runtime=model_payload["runtime"],
                license_id=str(model_payload["license_id"]),
                max_input_tokens=int(model_payload["max_input_tokens"]),
            )
            records: list[VectorRecord] = []
            for item in payload["records"]:
                values = _decode(str(item["vector"]), str(item["sha256"]), model.dimensions)
                if values is None:
                    return err("IO_FAILURE")
                records.append(
                    VectorRecord(
                        key=str(item["key"]),
                        note_id=NoteId(str(item["note_id"])),
                        node_id=StructuralNodeId(str(item["node_id"])),
                        span=SourceSpan(
                            int(item["start_byte"]),
                            int(item["end_byte"]),
                            int(item["start_line"]),
                            int(item["end_line"]),
                            int(item["start_column"]),
                            int(item["end_column"]),
                        ),
                        input_hash=ContentHash(str(item["input_hash"])),
                        values=values,
                    )
                )
            manifest = VectorManifest(
                generation=generation,
                revision=Revision(str(payload["revision"])),
                profile_digest=profile_digest,
                variant=variant,
                model=model,
                records=tuple(records),
            )
        except (KeyError, TypeError, ValueError):
            return err("IO_FAILURE")
        return ok(VectorIndex(manifest))


def _encode_payload(values: tuple[float, ...]) -> dict[str, str]:
    payload, digest = _encode(values)
    return {"vector": payload, "sha256": digest}


__all__ = [
    "MAX_DENSE_VECTORS",
    "VECTOR_SCHEMA_VERSION",
    "FileVectorStore",
    "VectorIndex",
    "VectorManifest",
    "VectorRecord",
    "vector_key",
]
