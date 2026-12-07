from __future__ import annotations

import pytest

from knot_base.domain.records import EmbeddingModelInfo, EmbeddingRequest, ProviderManifest


def test_embedding_request_carries_model_version_pooling_and_input_options() -> None:
    request = EmbeddingRequest(
        texts=("one", "two"),
        model="local-embed",
        dimensions=384,
        model_version="2026-01",
        pooling="mean",
        normalize=True,
    )
    assert request.model_version == "2026-01"
    assert request.pooling == "mean"
    assert request.normalize is True
    with pytest.raises(ValueError):
        EmbeddingRequest(texts=("one",), model="local-embed", dimensions=384, pooling="unknown")  # type: ignore[arg-type]


def test_embedding_model_info_requires_license_version_and_valid_dimensions() -> None:
    info = EmbeddingModelInfo(
        model_id="local-embed",
        model_version="2026-01",
        dimensions=384,
        pooling="mean",
        runtime="local",
        license_id="Apache-2.0",
        max_input_tokens=2048,
    )
    assert info.runtime == "local"
    with pytest.raises(ValueError):
        EmbeddingModelInfo(
            model_id="local-embed",
            model_version="2026-01",
            dimensions=384,
            pooling="mean",
            license_id="",
        )
    with pytest.raises(ValueError):
        EmbeddingModelInfo(
            model_id="local-embed",
            model_version="2026-01",
            dimensions=0,
            pooling="mean",
            license_id="Apache-2.0",
        )


def test_provider_manifest_cannot_claim_offline_and_network_at_once() -> None:
    local = ProviderManifest(
        name="offline-search",
        version="1",
        license_id="MIT",
        kind="search",
        offline=True,
    )
    assert local.requires_network is False
    with pytest.raises(ValueError):
        ProviderManifest(
            name="remote-search",
            version="1",
            license_id="MIT",
            kind="search",
            offline=True,
            requires_network=True,
        )
