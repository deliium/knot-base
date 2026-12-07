"""Optional CPU-only local embedding adapter with an explicit qualification boundary.

No weights ship with Knot Base. A trusted operator may provision an allowlisted profile
under ``XDG_DATA_HOME/knot-base/models/<profile>/``. The adapter validates the manifest and
every listed artifact digest before calling an injected, self-contained inference
function. Without an admitted native runtime the provider returns ``UNAVAILABLE`` and the
normal vectorless path continues. Real-model qualification is reported separately and is
never simulated here.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from knot_base.domain.records import EmbeddingModelInfo, EmbeddingRequest, Vector
from knot_base.domain.results import Result, err, ok

PROFILE_ID = "multilingual-e5-small"
MODEL_ID = "intfloat/multilingual-e5-small"
MODEL_VERSION = "onnx-cpu-v1"
MODEL_DIMENSIONS = 384
MODEL_LICENSE = "MIT"
MAX_TEXTS = 16
MAX_TEXT_BYTES = 8 * 1024
MAX_ARTIFACT_BYTES = 500 * 1024 * 1024
_MANIFEST_BYTES = 64 * 1024
_ALLOWED_MANIFEST_KEYS = {
    "schema_version",
    "profile_id",
    "model_id",
    "model_version",
    "dimensions",
    "pooling",
    "normalization",
    "query_prefix",
    "passage_prefix",
    "runtime",
    "license_id",
    "max_input_tokens",
    "artifacts",
}

Inference = Callable[[tuple[str, ...]], tuple[tuple[float, ...], ...]]


@dataclass(frozen=True, slots=True)
class LocalModelProfile:
    profile_id: str
    digest: str
    model: EmbeddingModelInfo
    query_prefix: str
    passage_prefix: str
    artifacts: tuple[tuple[str, str, int], ...]
    directory: Path


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def load_profile(directory: Path, *, expected_profile: str = PROFILE_ID) -> Result[LocalModelProfile]:
    """Validate an operator-provisioned profile manifest and artifact digests."""

    if not isinstance(directory, Path) or not directory.is_absolute():
        return err("INVALID_ARGUMENT")
    try:
        if any(part == ".." for part in directory.parts):
            return err("UNSAFE_PATH")
        metadata = os.lstat(directory)
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            return err("UNSAFE_PATH")
        if metadata.st_uid != os.getuid():
            return err("UNSAFE_PATH")
        manifest_path = directory / "manifest.json"
        manifest_meta = os.lstat(manifest_path)
        if stat.S_ISLNK(manifest_meta.st_mode) or not stat.S_ISREG(manifest_meta.st_mode):
            return err("UNSAFE_PATH")
        if manifest_meta.st_size > _MANIFEST_BYTES:
            return err("INVALID_ARGUMENT")
        raw = manifest_path.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        return err("NOT_FOUND")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return err("UNAVAILABLE")
    if not isinstance(payload, dict) or set(payload) != _ALLOWED_MANIFEST_KEYS:
        return err("UNAVAILABLE")
    try:
        if payload["schema_version"] != 1:
            return err("UNAVAILABLE")
        if payload["profile_id"] != expected_profile:
            return err("UNAVAILABLE")
        if payload["model_id"] != MODEL_ID or payload["model_version"] != MODEL_VERSION:
            return err("UNAVAILABLE")
        if int(payload["dimensions"]) != MODEL_DIMENSIONS:
            return err("UNAVAILABLE")
        if payload["pooling"] != "mean" or payload["normalization"] != "l2":
            return err("UNAVAILABLE")
        if payload["runtime"] != "local" or payload["license_id"] != MODEL_LICENSE:
            return err("UNAVAILABLE")
        query_prefix = str(payload["query_prefix"])
        passage_prefix = str(payload["passage_prefix"])
        if query_prefix != "query: " or passage_prefix != "passage: ":
            return err("UNAVAILABLE")
        artifacts_raw = payload["artifacts"]
        if not isinstance(artifacts_raw, list) or not artifacts_raw:
            return err("UNAVAILABLE")
        artifacts: list[tuple[str, str, int]] = []
        for item in artifacts_raw:
            if not isinstance(item, dict) or set(item) != {"path", "sha256", "size"}:
                return err("UNAVAILABLE")
            relative = str(item["path"])
            if relative.startswith("/") or ".." in relative.split("/") or "\\" in relative:
                return err("UNSAFE_PATH")
            digest = str(item["sha256"])
            size = int(item["size"])
            if len(digest) != 64 or size <= 0 or size > MAX_ARTIFACT_BYTES:
                return err("UNAVAILABLE")
            candidate = directory / relative
            file_meta = os.lstat(candidate)
            if stat.S_ISLNK(file_meta.st_mode) or not stat.S_ISREG(file_meta.st_mode) or file_meta.st_size != size:
                return err("UNAVAILABLE")
            if _digest(candidate.read_bytes()) != digest:
                return err("UNAVAILABLE")
            artifacts.append((relative, digest, size))
        model = EmbeddingModelInfo(
            model_id=MODEL_ID,
            model_version=MODEL_VERSION,
            dimensions=MODEL_DIMENSIONS,
            pooling="mean",
            runtime="local",
            license_id=MODEL_LICENSE,
            max_input_tokens=int(payload["max_input_tokens"]),
        )
    except (KeyError, TypeError, ValueError):
        return err("UNAVAILABLE")
    material = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return ok(
        LocalModelProfile(
            profile_id=expected_profile,
            digest=_digest(material),
            model=model,
            query_prefix=query_prefix,
            passage_prefix=passage_prefix,
            artifacts=tuple(artifacts),
            directory=directory,
        )
    )


class LocalEmbeddingProvider:
    """Typed provider; inference is injected only after native qualification."""

    def __init__(self, profile: LocalModelProfile | None, inference: Inference | None = None) -> None:
        self._profile = profile
        self._inference = inference

    def model_info(self) -> Result[EmbeddingModelInfo]:
        if self._profile is None or self._inference is None:
            return err("UNAVAILABLE")
        return ok(self._profile.model)

    def embed(self, request: EmbeddingRequest) -> Result[tuple[Vector, ...]]:
        if self._profile is None or self._inference is None:
            return err("UNAVAILABLE")
        if request.model != self._profile.model.model_id:
            return err("INVALID_ARGUMENT")
        if request.dimensions != self._profile.model.dimensions:
            return err("INVALID_ARGUMENT")
        if request.pooling not in {"mean", "none"}:
            return err("INVALID_ARGUMENT")
        if len(request.texts) > MAX_TEXTS:
            return err("INVALID_ARGUMENT")
        prefix = self._profile.query_prefix if request.purpose == "query" else self._profile.passage_prefix
        prepared: list[str] = []
        for text in request.texts:
            if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
                return err("INVALID_ARGUMENT")
            prepared.append(prefix + text)
        try:
            raw = self._inference(tuple(prepared))
        except Exception:
            return err("UNAVAILABLE")
        if len(raw) != len(prepared):
            return err("UNAVAILABLE")
        vectors: list[Vector] = []
        for values in raw:
            if len(values) != self._profile.model.dimensions:
                return err("UNAVAILABLE")
            if not all(math.isfinite(value) for value in values):
                return err("UNAVAILABLE")
            norm = math.sqrt(sum(value * value for value in values))
            if norm <= 0:
                return err("UNAVAILABLE")
            vectors.append(Vector(tuple(float(value) / norm for value in values)))
        return ok(tuple(vectors))


__all__ = [
    "MAX_TEXTS",
    "MAX_TEXT_BYTES",
    "MODEL_DIMENSIONS",
    "MODEL_ID",
    "MODEL_VERSION",
    "PROFILE_ID",
    "Inference",
    "LocalEmbeddingProvider",
    "LocalModelProfile",
    "load_profile",
]
