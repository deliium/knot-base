from __future__ import annotations

import math

import pytest

from knot_base.adapters.vector_store import (
    FileVectorStore,
    VectorManifest,
    VectorRecord,
    vector_key,
)
from knot_base.domain.identity import ContentHash, NoteId, Revision, StructuralNodeId
from knot_base.domain.records import EmbeddingModelInfo
from knot_base.domain.results import Err, Ok
from knot_base.domain.structure import SourceSpan


def span() -> SourceSpan:
    return SourceSpan(0, 10, 1, 1, 0, 10)


def record(value: float, note: str = "20000000-0000-4000-8000-000000000001") -> VectorRecord:
    return VectorRecord(
        key=vector_key(
            input_hash=ContentHash("a" * 64),
            variant="heading-leaf-v1",
            profile_digest="p" * 64,
            span=span(),
        ),
        note_id=NoteId.parse(note),
        node_id=StructuralNodeId("node-1"),
        span=span(),
        input_hash=ContentHash("a" * 64),
        values=(value, math.sqrt(max(0.0, 1 - value * value))),
    )


def manifest(records: tuple[VectorRecord, ...]) -> VectorManifest:
    return VectorManifest(
        generation="g" * 64,
        revision=Revision("r" * 64),
        profile_digest="p" * 64,
        variant="heading-leaf-v1",
        model=EmbeddingModelInfo(
            model_id="intfloat/multilingual-e5-small",
            model_version="onnx-cpu-v1",
            dimensions=2,
            pooling="mean",
            license_id="MIT",
        ),
        records=records,
    )


def test_round_trip_and_cosine_ordering(tmp_path) -> None:
    store = FileVectorStore(tmp_path)
    low = record(0.1)
    high = VectorRecord(
        key="b" * 64,
        note_id=NoteId.parse("20000000-0000-4000-8000-000000000002"),
        node_id=StructuralNodeId("node-2"),
        span=span(),
        input_hash=ContentHash("a" * 64),
        values=(0.9, math.sqrt(1 - 0.9 * 0.9)),
    )
    published = store.publish(manifest((low, high)))
    assert isinstance(published, Ok)
    loaded = store.load("g" * 64, "p" * 64, "heading-leaf-v1")
    assert isinstance(loaded, Ok)
    outcome = loaded.value.search((1.0, 0.0), limit=2)
    assert isinstance(outcome, Ok)
    assert outcome.value[0].note_id.value == "20000000-0000-4000-8000-000000000002"


def test_missing_or_wrong_variant_is_not_found(tmp_path) -> None:
    store = FileVectorStore(tmp_path)
    assert isinstance(store.publish(manifest((record(0.5),))), Ok)
    wrong = store.load("g" * 64, "p" * 64, "raw-leaf-v1")
    assert isinstance(wrong, Err)
    assert wrong.error.code == "NOT_FOUND"
    missing = store.load("0" * 64, "p" * 64, "heading-leaf-v1")
    assert isinstance(missing, Err)
    assert missing.error.code == "NOT_FOUND"


def test_corrupt_vector_payload_is_rejected(tmp_path) -> None:
    store = FileVectorStore(tmp_path)
    assert isinstance(store.publish(manifest((record(0.5),))), Ok)
    path = tmp_path / "vectors" / ("p" * 64) / "heading-leaf-v1" / ("g" * 64 + ".json")
    payload = path.read_text(encoding="utf-8")
    path.write_text(payload.replace('"vector":"', '"vector":"AAAA'), encoding="utf-8")
    outcome = store.load("g" * 64, "p" * 64, "heading-leaf-v1")
    assert isinstance(outcome, Err)
    assert outcome.error.code == "IO_FAILURE"


def test_manifest_rejects_dimension_mismatch() -> None:
    bad = VectorRecord(
        key="b" * 64,
        note_id=NoteId.parse("20000000-0000-4000-8000-000000000001"),
        node_id=StructuralNodeId("node-2"),
        span=span(),
        input_hash=ContentHash("a" * 64),
        values=(0.1, 0.2, 0.3),
    )
    with pytest.raises(ValueError):
        manifest((bad,))
