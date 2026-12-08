from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from knot_base.domain.evaluation import (
    CorpusEntry,
    CorpusManifest,
    EvidenceAlternative,
    SubsetSpec,
    canonical_json_bytes,
    parse_judgments,
    sha256_hex,
    subset_digest,
)

HASH = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)


def _manifest(public_hash: str, label_hash: str) -> CorpusManifest:
    return CorpusManifest(
        schema_version=1,
        corpus_id="kb-eval-v1",
        revision="r1",
        subsets={"smoke": SubsetSpec("1" * 64, "2" * 64)},
        entries=(
            CorpusEntry("vault", "vault/smoke/a.md", "smoke", 1, public_hash),
            CorpusEntry("judgment", "judgments-smoke.json", "smoke", 1, label_hash),
        ),
    )


@settings(max_examples=30, deadline=None)
@given(HASH, HASH)
def test_digest_projection_separates_public_and_labels(public_hash: str, label_hash: str) -> None:
    manifest = _manifest(public_hash, label_hash)
    public = subset_digest(manifest, "smoke", frozenset({"vault", "query"}))
    labels = subset_digest(manifest, "smoke", frozenset({"judgment"}))
    assert len(public) == 64 and len(labels) == 64
    other = _manifest("f" * 64, label_hash)
    assert subset_digest(other, "smoke", frozenset({"judgment"})) == labels
    if public_hash != "f" * 64:
        assert subset_digest(other, "smoke", frozenset({"vault", "query"})) != public


@settings(max_examples=30, deadline=None)
@given(st.dictionaries(st.text(min_size=1, max_size=8), st.integers(), max_size=8))
def test_canonical_json_is_key_order_independent(mapping: dict[str, int]) -> None:
    reversed_mapping = dict(reversed(list(mapping.items())))
    assert canonical_json_bytes(mapping) == canonical_json_bytes(reversed_mapping)


@settings(max_examples=50, deadline=None)
@given(st.integers(min_value=-5, max_value=10), st.integers(min_value=-5, max_value=10))
def test_invalid_spans_are_rejected(start: int, end: int) -> None:
    note_id = "dfbe2e13-98a3-4524-80e0-5ac2e85a37f1"
    payload = {
        "schema_version": 1,
        "judgments": [
            {
                "query_id": "q1",
                "expected": "answer",
                "atoms": [{"value": "7"}],
                "evidence_groups": [
                    {
                        "alternatives": [
                            {
                                "note_id": note_id,
                                "source_namespace": "note",
                                "source_id": "x.md",
                                "content_hash": "0" * 64,
                                "start_byte": start,
                                "end_byte": end,
                                "grade": 2,
                            }
                        ]
                    }
                ],
                "relation_paths": [],
            }
        ],
    }
    if start >= 0 and end > start:
        parsed = parse_judgments(payload)
        assert parsed[0].evidence_groups[0].alternatives[0].start_byte == start
    else:
        try:
            parse_judgments(payload)
        except ValueError:
            return
        raise AssertionError("invalid span was accepted")


@settings(max_examples=20, deadline=None)
@given(st.binary(max_size=256))
def test_identical_bytes_have_identical_digest(payload: bytes) -> None:
    assert sha256_hex(payload) == sha256_hex(bytes(payload)) == sha256_hex(payload)


def test_evidence_alternative_requires_canonical_uuid() -> None:
    try:
        EvidenceAlternative("AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA", "note", "x", "0" * 64, 0, 1, 1)
    except ValueError:
        return
    raise AssertionError("uppercase UUID accepted")
