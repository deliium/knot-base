from __future__ import annotations

import json
import shutil
import uuid
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from knot_base.adapters.eval_corpus import load_corpus, load_judgments, load_queries
from knot_base.domain.evaluation import (
    CorpusEntry,
    CorpusFile,
    CorpusManifest,
    EvidenceAlternative,
    JudgmentV1,
    SubsetSpec,
    VerifiedCorpus,
    canonical_json_bytes,
    parse_judgments,
    parse_manifest,
    sha256_hex,
    subset_digest,
)
from knot_base.domain.identity import NoteId
from knot_base.domain.results import Err, Ok

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "evaluation" / "v1"
CORPUS_ID = "kb-eval-v1"


def _copy_fixture(tmp_path: Path) -> Path:
    destination = tmp_path / "corpus"
    shutil.copytree(FIXTURE, destination)
    return destination


def _verified(subset: str) -> VerifiedCorpus:
    loaded = load_corpus(CORPUS_ID, FIXTURE, subset)
    assert isinstance(loaded, Ok)
    return loaded.value


def test_smoke_and_medium_verify_with_sealed_digests() -> None:
    smoke = _verified("smoke")
    medium = _verified("medium")
    assert len(smoke.public_files) == 23
    assert len(smoke.judgment_files) == 2
    assert len(medium.public_files) == 67
    assert len(medium.judgment_files) == 2
    assert smoke.public_sha256 != smoke.judgment_sha256
    assert medium.public_sha256 != medium.judgment_sha256

    smoke_queries = load_queries(smoke)
    medium_queries = load_queries(medium)
    assert isinstance(smoke_queries, Ok) and isinstance(medium_queries, Ok)
    assert len(smoke_queries.value) >= 12
    assert len(medium_queries.value) >= 60
    tags = {tag for query in medium_queries.value for tag in query.tags}
    assert {"long-source", "multi-hop", "unsupported"} <= tags

    judgments = load_judgments(medium)
    assert isinstance(judgments, Ok)
    outcomes = {judgment.expected for judgment in judgments.value}
    assert {"answer", "abstain"} <= outcomes
    assert any(judgment.relation_paths for judgment in judgments.value)


def test_tampered_public_input_fails_closed(tmp_path: Path) -> None:
    bundle = _copy_fixture(tmp_path)
    note = next(iter(bundle.glob("vault/smoke/*.md")))
    note.write_bytes(note.read_bytes() + b"\n")
    loaded = load_corpus(CORPUS_ID, bundle, "smoke")
    assert isinstance(loaded, Err)
    assert loaded.error.code == "STALE_REVISION"


def test_tampered_label_fails_closed(tmp_path: Path) -> None:
    bundle = _copy_fixture(tmp_path)
    labels = bundle / "judgments-smoke.json"
    payload = json.loads(labels.read_text(encoding="utf-8"))
    payload["judgments"][0]["reason"] = "edited after review"
    labels.write_text(json.dumps(payload), encoding="utf-8")
    loaded = load_corpus(CORPUS_ID, bundle, "smoke")
    assert isinstance(loaded, Err)
    assert loaded.error.code == "STALE_REVISION"


def test_manifest_pin_and_review_edit(tmp_path: Path) -> None:
    bundle = _copy_fixture(tmp_path)
    pinned = sha256_hex((FIXTURE / "manifest.json").read_bytes())
    original = _verified("smoke")
    manifest_payload = json.loads((FIXTURE / "manifest.json").read_text(encoding="utf-8"))

    (bundle / "JUDGMENTS.md").write_bytes((bundle / "JUDGMENTS.md").read_bytes() + b"review note\n")
    unpinned = load_corpus(CORPUS_ID, bundle, "smoke")
    assert isinstance(unpinned, Err)
    assert unpinned.error.code == "STALE_REVISION"

    pinned_result = load_corpus(CORPUS_ID, bundle, "smoke", expected_manifest_sha256=pinned)
    assert isinstance(pinned_result, Err)
    assert pinned_result.error.code == "STALE_REVISION"

    # A regenerated manifest records the new review hash while both reviewed
    # projections stay exactly what the reviewer approved.
    regenerated = json.loads(json.dumps(manifest_payload))
    for entry in regenerated["entries"]:
        if entry["relative_path"] == "JUDGMENTS.md":
            payload = (bundle / "JUDGMENTS.md").read_bytes()
            entry["size_bytes"] = len(payload)
            entry["sha256"] = sha256_hex(payload)
    rebuilt = parse_manifest(regenerated)
    assert subset_digest(rebuilt, "smoke", frozenset({"vault", "source", "asset", "query"})) == (original.public_sha256)
    assert subset_digest(rebuilt, "smoke", frozenset({"judgment", "case"})) == original.judgment_sha256
    assert sha256_hex(canonical_json_bytes(regenerated)) != sha256_hex(canonical_json_bytes(manifest_payload))


def test_wrong_corpus_and_unknown_subset() -> None:
    wrong = load_corpus("other-corpus", FIXTURE, "smoke")
    assert isinstance(wrong, Err) and wrong.error.code == "INVALID_ARGUMENT"
    unknown = load_corpus(CORPUS_ID, FIXTURE, "large")
    assert isinstance(unknown, Err) and unknown.error.code == "NOT_FOUND"


def test_manifest_rejects_duplicate_and_oversized_entries() -> None:
    entry = {
        "role": "vault",
        "relative_path": "vault/smoke/a.md",
        "subset": "smoke",
        "size_bytes": 1,
        "sha256": "0" * 64,
    }
    spec = {"public_sha256": "1" * 64, "judgment_sha256": "2" * 64}
    with pytest.raises(ValueError):
        CorpusManifest(
            schema_version=1,
            corpus_id=CORPUS_ID,
            revision="r1",
            subsets={"smoke": SubsetSpec(**spec)},
            entries=(CorpusEntry(**entry), CorpusEntry(**entry)),
        )
    with pytest.raises(ValueError):
        CorpusEntry(
            role="vault",
            relative_path="vault/smoke/big.md",
            subset="smoke",
            size_bytes=9 * 1024 * 1024,
            sha256="0" * 64,
        )
    with pytest.raises(ValueError):
        parse_manifest(
            {
                "schema_version": 1,
                "corpus_id": CORPUS_ID,
                "revision": "r1",
                "subsets": {"smoke": spec},
                "entries": [entry, {**entry, "relative_path": "vault/smoke/a.MD"}],
            }
        )


def _spanning_corpus(
    start_byte: int, end_byte: int, *, note_uuid: str | None = None, content_hash: str | None = None
) -> VerifiedCorpus:
    raw = (
        "---\nid: dfbe2e13-98a3-4524-80e0-5ac2e85a37f1\n---\n\nзначение: 7\r\n"  # noqa: RUF001
        "хвост\r\n"
    ).encode()
    note_id = note_uuid or "dfbe2e13-98a3-4524-80e0-5ac2e85a37f1"
    query_payload = {
        "schema_version": 1,
        "queries": [
            {
                "query_id": "q1",
                "text": "What is значение?",
                "language": "ru",
                "subset": "smoke",
                "tags": ["direct"],
                "family_id": "f1",
            }
        ],
    }
    query_data = canonical_json_bytes(query_payload)
    query_file = CorpusFile(
        role="query",
        relative_path="queries-smoke.json",
        subset="smoke",
        sha256=sha256_hex(query_data),
        data=query_data,
    )
    note_file = CorpusFile(
        role="vault",
        relative_path="vault/smoke/note.md",
        subset="smoke",
        sha256=sha256_hex(raw),
        data=raw,
    )
    judgment_payload = {
        "schema_version": 1,
        "judgments": [
            {
                "query_id": "q1",
                "expected": "answer",
                "atoms": [{"value": "7", "unit": "units", "version": "v1"}],
                "evidence_groups": [
                    {
                        "alternatives": [
                            {
                                "note_id": note_id,
                                "source_namespace": "note",
                                "source_id": "vault/smoke/note.md",
                                "content_hash": content_hash or sha256_hex(raw),
                                "start_byte": start_byte,
                                "end_byte": end_byte,
                                "grade": 2,
                            }
                        ]
                    }
                ],
                "relation_paths": [],
            }
        ],
    }
    judgment_data = canonical_json_bytes(judgment_payload)
    judgment_file = CorpusFile(
        role="judgment",
        relative_path="judgments-smoke.json",
        subset="smoke",
        sha256=sha256_hex(judgment_data),
        data=judgment_data,
    )
    return VerifiedCorpus(
        corpus_id=CORPUS_ID,
        revision="r1",
        subset="smoke",
        manifest_sha256="3" * 64,
        public_sha256="4" * 64,
        judgment_sha256="5" * 64,
        public_files=(note_file, query_file),
        judgment_files=(judgment_file,),
    )


def test_judgment_span_and_identity_validation() -> None:
    raw = (
        "---\nid: dfbe2e13-98a3-4524-80e0-5ac2e85a37f1\n---\n\nзначение: 7\r\n"  # noqa: RUF001
        "хвост\r\n"
    ).encode()
    needle = "значение: 7".encode()
    start = raw.index(needle)
    end = start + len(needle)

    good = load_judgments(_spanning_corpus(start, end))
    assert isinstance(good, Ok) and len(good.value) == 1

    split = load_judgments(_spanning_corpus(start + 1, end))
    assert isinstance(split, Err) and split.error.code == "INVALID_ARGUMENT"

    out_of_bounds = load_judgments(_spanning_corpus(start, len(raw) + 1))
    assert isinstance(out_of_bounds, Err) and out_of_bounds.error.code == "INVALID_ARGUMENT"

    dangling = load_judgments(_spanning_corpus(start, end, note_uuid="11111111-1111-4111-8111-111111111111"))
    assert isinstance(dangling, Err) and dangling.error.code == "IDENTITY_CONFLICT"

    stale = load_judgments(_spanning_corpus(start, end, content_hash="0" * 64))
    assert isinstance(stale, Err) and stale.error.code == "STALE_REVISION"


def test_parse_judgments_rejects_wrong_uuid_and_grade() -> None:
    base = {
        "schema_version": 1,
        "judgments": [
            {
                "query_id": "q1",
                "expected": "answer",
                "atoms": [],
                "evidence_groups": [
                    {
                        "alternatives": [
                            {
                                "note_id": "not-a-uuid",
                                "source_namespace": "note",
                                "source_id": "x.md",
                                "content_hash": "0" * 64,
                                "start_byte": 0,
                                "end_byte": 1,
                                "grade": 2,
                            }
                        ]
                    }
                ],
                "relation_paths": [],
            }
        ],
    }
    with pytest.raises(ValueError):
        parse_judgments(base)
    base["judgments"][0]["evidence_groups"][0]["alternatives"][0]["note_id"] = str(
        NoteId.from_uuid(uuid.UUID("dfbe2e13-98a3-4524-80e0-5ac2e85a37f1"))
    )
    base["judgments"][0]["evidence_groups"][0]["alternatives"][0]["grade"] = 3
    with pytest.raises(ValueError):
        parse_judgments(base)


def test_duplicate_query_ids_rejected() -> None:
    payload = {
        "schema_version": 1,
        "judgments": [
            {"query_id": "q1", "expected": "abstain", "atoms": [], "evidence_groups": [], "relation_paths": []},
            {"query_id": "q1", "expected": "abstain", "atoms": [], "evidence_groups": [], "relation_paths": []},
        ],
    }
    with pytest.raises(ValueError):
        parse_judgments(payload)


def test_subset_digest_tracks_projection_role() -> None:
    public_entry = CorpusEntry("vault", "vault/smoke/a.md", "smoke", 1, "0" * 64)
    label_entry = CorpusEntry("judgment", "judgments-smoke.json", "smoke", 1, "1" * 64)
    manifest = CorpusManifest(
        schema_version=1,
        corpus_id=CORPUS_ID,
        revision="r1",
        subsets={"smoke": SubsetSpec("2" * 64, "3" * 64)},
        entries=(public_entry, label_entry),
    )
    public_before = subset_digest(manifest, "smoke", frozenset({"vault", "query"}))
    label_before = subset_digest(manifest, "smoke", frozenset({"judgment"}))
    changed_public = CorpusManifest(
        schema_version=1,
        corpus_id=CORPUS_ID,
        revision="r1",
        subsets={"smoke": SubsetSpec("2" * 64, "3" * 64)},
        entries=(CorpusEntry("vault", "vault/smoke/a.md", "smoke", 2, "4" * 64), label_entry),
    )
    assert subset_digest(changed_public, "smoke", frozenset({"vault", "query"})) != public_before
    assert subset_digest(changed_public, "smoke", frozenset({"judgment"})) == label_before
    changed_label = CorpusManifest(
        schema_version=1,
        corpus_id=CORPUS_ID,
        revision="r1",
        subsets={"smoke": SubsetSpec("2" * 64, "3" * 64)},
        entries=(public_entry, CorpusEntry("judgment", "judgments-smoke.json", "smoke", 2, "5" * 64)),
    )
    assert subset_digest(changed_label, "smoke", frozenset({"judgment"})) != label_before
    assert subset_digest(changed_label, "smoke", frozenset({"vault", "query"})) == public_before


def test_contradictory_and_unanswerable_labels_exist() -> None:
    medium = _verified("medium")
    judgments = load_judgments(medium)
    assert isinstance(judgments, Ok)
    reasons = [judgment.reason for judgment in judgments.value if judgment.expected == "abstain"]
    assert len(reasons) >= 10
    versions = {atom.version for judgment in judgments.value for atom in judgment.atoms if atom.version}
    assert versions
    assert all(group.alternatives for judgment in judgments.value for group in judgment.evidence_groups)
    assert EvidenceAlternative(
        note_id="dfbe2e13-98a3-4524-80e0-5ac2e85a37f1",
        source_namespace="note",
        source_id="x.md",
        content_hash="0" * 64,
        start_byte=0,
        end_byte=1,
        grade=1,
    )


def test_judgment_type_is_frozen() -> None:
    judgment = JudgmentV1("q1", "abstain", (), (), ())
    with pytest.raises(FrozenInstanceError):
        judgment.query_id = "q2"  # type: ignore[misc]
