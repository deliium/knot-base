from __future__ import annotations

import hashlib
import json
from pathlib import Path

from knot_base.adapters.local_embeddings import (
    MODEL_DIMENSIONS,
    MODEL_ID,
    MODEL_LICENSE,
    MODEL_VERSION,
    PROFILE_ID,
    LocalEmbeddingProvider,
    load_profile,
)
from knot_base.domain.records import EmbeddingRequest
from knot_base.domain.results import Err, Ok

ARTIFACT = b"not real weights"


def profile_dir(tmp_path: Path, *, corrupt: bool = False) -> Path:
    directory = tmp_path / "models" / PROFILE_ID
    directory.mkdir(parents=True)
    artifact = directory / "model.onnx"
    artifact.write_bytes(ARTIFACT)
    manifest = {
        "schema_version": 1,
        "profile_id": PROFILE_ID,
        "model_id": MODEL_ID,
        "model_version": MODEL_VERSION,
        "dimensions": MODEL_DIMENSIONS,
        "pooling": "mean",
        "normalization": "l2",
        "query_prefix": "query: ",
        "passage_prefix": "passage: ",
        "runtime": "local",
        "license_id": MODEL_LICENSE,
        "max_input_tokens": 512,
        "artifacts": [
            {
                "path": "model.onnx",
                "sha256": ("0" * 64 if corrupt else hashlib.sha256(ARTIFACT).hexdigest()),
                "size": len(ARTIFACT),
            }
        ],
    }
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return directory


def test_missing_runtime_is_unavailable_and_never_fakes_embeddings() -> None:
    provider = LocalEmbeddingProvider(None)
    assert isinstance(provider.model_info(), Err)
    request = EmbeddingRequest(
        texts=("hello",), model=MODEL_ID, dimensions=MODEL_DIMENSIONS, pooling="mean", purpose="query"
    )
    assert isinstance(provider.embed(request), Err)


def test_validated_profile_with_injected_inference_normalizes(tmp_path: Path) -> None:
    loaded = load_profile(profile_dir(tmp_path))
    assert isinstance(loaded, Ok), loaded
    seen: list[tuple[str, ...]] = []

    vector = (0.6,) + (0.0,) * (MODEL_DIMENSIONS - 2) + (0.8,)

    def inference(texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
        seen.append(texts)
        return tuple(vector for _ in texts)

    provider = LocalEmbeddingProvider(loaded.value, inference)
    request = EmbeddingRequest(
        texts=("архив",), model=MODEL_ID, dimensions=MODEL_DIMENSIONS, pooling="mean", purpose="query"
    )
    outcome = provider.embed(request)
    assert isinstance(outcome, Ok), outcome
    assert seen == [("query: архив",)]
    vector = outcome.value[0]
    assert abs(sum(value * value for value in vector.values) - 1.0) < 1e-9


def test_corrupt_artifact_is_refused(tmp_path: Path) -> None:
    outcome = load_profile(profile_dir(tmp_path, corrupt=True))
    assert isinstance(outcome, Err)
    assert outcome.error.code == "UNAVAILABLE"


def test_oversized_input_is_rejected(tmp_path: Path) -> None:
    loaded = load_profile(profile_dir(tmp_path))
    assert isinstance(loaded, Ok)
    provider = LocalEmbeddingProvider(
        loaded.value,
        lambda texts: tuple((1.0,) + (0.0,) * (MODEL_DIMENSIONS - 1) for _ in texts),
    )
    request = EmbeddingRequest(
        texts=("x" * 9000,),
        model=MODEL_ID,
        dimensions=MODEL_DIMENSIONS,
        pooling="mean",
    )
    assert isinstance(provider.embed(request), Err)
