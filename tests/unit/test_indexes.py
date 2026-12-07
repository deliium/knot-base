from __future__ import annotations

import pytest

from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.indexes import IndexFingerprint
from knot_base.domain.structure import AssetHash

NOTE = NoteId.parse("65f2f872-b9f1-4e31-81d1-51328562b089")
HASH = ContentHash.of_bytes(b"note")
ASSET = AssetHash(VaultRelativePath("assets/specimen.png"), ContentHash.of_bytes(b"image"))


def fingerprint(**overrides: object) -> IndexFingerprint:
    values: dict[str, object] = {
        "schema_version": 1,
        "index_kind": "structural",
        "index_version": "structural-v1",
        "parser_version": "parser-v1",
        "note_id": NOTE,
        "note_content_hash": HASH,
        "asset_hashes": (ASSET,),
    }
    values.update(overrides)
    return IndexFingerprint(**values)  # type: ignore[arg-type]


def test_index_is_stale_when_any_invalidation_input_changes() -> None:
    current = fingerprint()
    assert not current.is_stale(fingerprint())
    assert current.is_stale(fingerprint(note_content_hash=ContentHash.of_bytes(b"edited")))
    assert current.is_stale(fingerprint(parser_version="parser-v2"))
    assert current.is_stale(fingerprint(index_version="structural-v2"))
    assert current.is_stale(
        fingerprint(
            asset_hashes=(AssetHash(VaultRelativePath("assets/specimen.png"), ContentHash.of_bytes(b"new image")),)
        )
    )


def test_semantic_indexes_require_complete_embedding_metadata() -> None:
    with pytest.raises(ValueError):
        fingerprint(index_kind="semantic")
    semantic = fingerprint(
        index_kind="semantic",
        embedding_model="local-embed",
        embedding_model_version="1",
        embedding_dimensions=384,
        embedding_pooling="mean",
    )
    assert semantic.embedding_dimensions == 384
    with pytest.raises(ValueError):
        fingerprint(
            index_kind="semantic",
            embedding_model="local-embed",
            embedding_model_version="1",
            embedding_dimensions=0,
            embedding_pooling="mean",
        )


def test_unsupported_index_schema_is_rejected() -> None:
    with pytest.raises(ValueError):
        fingerprint(schema_version=2)


def test_non_semantic_indexes_cannot_hide_embedding_metadata() -> None:
    with pytest.raises(ValueError):
        fingerprint(embedding_model="local-embed")


def test_index_fingerprint_kinds_cannot_be_compared_across_domains() -> None:
    with pytest.raises(ValueError):
        fingerprint().is_stale(fingerprint(index_kind="lexical", index_version="lexical-v1"))


def test_asset_hashes_must_be_sorted_and_unique() -> None:
    other = AssetHash(VaultRelativePath("assets/z.png"), ContentHash.of_bytes(b"z"))
    with pytest.raises(ValueError):
        fingerprint(asset_hashes=(other, ASSET))
    with pytest.raises(ValueError):
        fingerprint(asset_hashes=(ASSET, ASSET))
