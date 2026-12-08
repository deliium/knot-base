from __future__ import annotations

import json
from pathlib import Path

from tests.compiler_support import EmptySearch, snapshot_for

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader
from knot_base.application.compiler_cache import CompilerCache
from knot_base.application.compiler_decisions import decide_topics
from knot_base.application.compiler_draft import (
    _head_key,
    load_compiler_draft,
    stage_compilation,
)
from knot_base.application.compiler_lineage import validate_lineage
from knot_base.application.compiler_render import render_draft
from knot_base.application.compiler_retrieval import gather_grounded_topics
from knot_base.domain.compilation import CompilationLimits, DraftEnvelope, review_manifest_hash
from knot_base.domain.compilation_codec import decode_envelope, encode_envelope
from knot_base.domain.identity import BlobKey, CacheKey, ContentHash, NoteId
from knot_base.domain.records import BlobRef
from knot_base.domain.results import Err, Ok


def _prepared(tmp_path: Path, offset: int = 0):  # type: ignore[no-untyped-def]
    snapshot = snapshot_for()
    grounded = gather_grounded_topics(snapshot, EmptySearch(snapshot.revision, "g"), CompilationLimits())
    assert isinstance(grounded, Ok)
    decisions = decide_topics(snapshot, grounded.value, limits=CompilationLimits())
    slots = sorted({item.target_slot for item in decisions if item.action == "CREATE" and item.target_slot})
    allocations = {
        slot: NoteId.parse(f"{index + offset:08d}-0000-4000-8000-{index + offset:012d}")
        for index, slot in enumerate(slots, start=1)
    }
    rendered = render_draft(snapshot, decisions, allocations)
    assert isinstance(rendered, Ok)
    coverage = validate_lineage(snapshot, rendered.value)
    assert isinstance(coverage, Ok)
    root = tmp_path / "data"
    store = DerivedStore(root)
    cache = CompilerCache(store, DerivedStoreReader(root))
    staged = stage_compilation(snapshot, rendered.value, coverage.value, cache, decisions=decisions)
    assert isinstance(staged, Ok)
    return snapshot, staged.value, cache, store  # type: ignore[return-value]


def _rewrite_envelope(cache: CompilerCache, store: DerivedStore, outcome: object, envelope: DraftEnvelope) -> None:  # type: ignore[no-untyped-def]
    raw = encode_envelope(envelope)
    blob = store.write_bytes(CacheKey(f"compiler/blob/{ContentHash.of_bytes(raw).value}"), raw)
    assert isinstance(blob, Ok)
    head = cache.read_pointer(_head_key(outcome.version.proposal_id))  # type: ignore[attr-defined]
    assert isinstance(head, Ok) and head.value is not None
    payload = json.loads(json.dumps(head.value))
    entry = payload["versions"][0]
    entry["blob"] = {
        "key": f"compiler/blob/{ContentHash.of_bytes(raw).value}",
        "hash": ContentHash.of_bytes(raw).value,
        "size": len(raw),
    }
    written = cache.write_pointer(_head_key(outcome.version.proposal_id), payload)  # type: ignore[attr-defined]
    assert isinstance(written, Ok)


def test_manifest_binds_distinct_generation_and_source_evidence(tmp_path: Path) -> None:
    snapshot, outcome, cache, _store = _prepared(tmp_path)
    loaded = load_compiler_draft(cache, outcome.version.proposal_id, outcome.version.revision_number)
    assert isinstance(loaded, Ok)
    envelope = loaded.value.envelope
    manifest = envelope.review_manifest
    assert manifest is not None
    assert envelope.schema_version == 2
    assert envelope.retrieval_generation == snapshot.retrieval_generation
    assert envelope.retrieval_generation != snapshot.revision
    assert manifest.manifest_hash == review_manifest_hash(manifest)
    assert manifest.assets
    assert manifest.outputs
    assert manifest.subject_hash == snapshot.raw_hash
    issue = next(item for item in envelope.change.issues if item.code == "COMPILER_REVIEW_MANIFEST")
    assert issue.subject_ref == manifest.manifest_hash.value


def test_changed_head_report_binding_is_refused(tmp_path: Path) -> None:
    _snapshot, outcome, cache, _store = _prepared(tmp_path)
    head = cache.read_pointer(_head_key(outcome.version.proposal_id))
    assert isinstance(head, Ok) and head.value is not None
    payload = json.loads(json.dumps(head.value))
    payload["versions"][0]["report"] = "0" * 64
    assert isinstance(cache.write_pointer(_head_key(outcome.version.proposal_id), payload), Ok)
    loaded = load_compiler_draft(cache, outcome.version.proposal_id, outcome.version.revision_number)
    assert isinstance(loaded, Err)


def test_changed_head_digest_is_refused(tmp_path: Path) -> None:
    _snapshot, outcome, cache, _store = _prepared(tmp_path)
    head = cache.read_pointer(_head_key(outcome.version.proposal_id))
    assert isinstance(head, Ok) and head.value is not None
    payload = json.loads(json.dumps(head.value))
    payload["versions"][0]["digest"] = "1" * 64
    assert isinstance(cache.write_pointer(_head_key(outcome.version.proposal_id), payload), Ok)
    loaded = load_compiler_draft(cache, outcome.version.proposal_id, outcome.version.revision_number)
    assert isinstance(loaded, Err)


def test_tampered_manifest_field_breaks_the_changeset_binding(tmp_path: Path) -> None:
    _snapshot, outcome, cache, store = _prepared(tmp_path)
    head = cache.read_pointer(_head_key(outcome.version.proposal_id))
    assert isinstance(head, Ok) and head.value is not None
    entry = head.value["versions"][0]
    blob = entry["blob"]
    reference = BlobRef(
        key=BlobKey(blob["key"]),
        content_hash=ContentHash(blob["hash"]),
        size=blob["size"],
    )
    original = cache.read_blob(reference)
    assert isinstance(original, Ok)
    envelope = decode_envelope(original.value)
    manifest = envelope.review_manifest
    assert manifest is not None
    tampered = type(manifest)(
        schema_version=manifest.schema_version,
        compiler_version=manifest.compiler_version,
        parser_version=manifest.parser_version,
        importer_version=manifest.importer_version,
        input_kind=manifest.input_kind,
        input_note_id=manifest.input_note_id,
        input_identity_mode=manifest.input_identity_mode,
        input_source_id=manifest.input_source_id,
        subject_ref=manifest.subject_ref,
        subject_path=manifest.subject_path,
        subject_hash=ContentHash.of_bytes(b"different"),
        snapshot_hash=manifest.snapshot_hash,
        vault_revision=manifest.vault_revision,
        retrieval_generation=manifest.retrieval_generation,
        inventory_digest=manifest.inventory_digest,
        policy_digest=manifest.policy_digest,
        git_head=manifest.git_head,
        checkout_binding=manifest.checkout_binding,
        assets=manifest.assets,
        outputs=manifest.outputs,
        decisions=manifest.decisions,
        link_migrations=manifest.link_migrations,
        report_hash=manifest.report_hash,
        inference_level=manifest.inference_level,
        inference_requests=manifest.inference_requests,
        inference_model_family=manifest.inference_model_family,
        manifest_hash=manifest.manifest_hash,
    )
    forged = type(envelope)(
        schema_version=envelope.schema_version,
        version=envelope.version,
        change=envelope.change,
        checkout_binding=envelope.checkout_binding,
        retrieval_generation=envelope.retrieval_generation,
        snapshot_hash=envelope.snapshot_hash,
        report_hash=envelope.report_hash,
        render_manifest=envelope.render_manifest,
        review_manifest=tampered,
        previous_version_digest=envelope.previous_version_digest,
        synthetic=envelope.synthetic,
    )
    _rewrite_envelope(cache, store, outcome, forged)
    loaded = load_compiler_draft(cache, outcome.version.proposal_id, outcome.version.revision_number)
    assert isinstance(loaded, Err)


def test_version_greater_than_one_links_its_predecessor(tmp_path: Path) -> None:
    snapshot = snapshot_for()
    grounded = gather_grounded_topics(snapshot, EmptySearch(snapshot.revision, "g"), CompilationLimits())
    assert isinstance(grounded, Ok)
    decisions = decide_topics(snapshot, grounded.value, limits=CompilationLimits())
    slots = sorted({item.target_slot for item in decisions if item.action == "CREATE" and item.target_slot})
    root = tmp_path / "data"
    store = DerivedStore(root)
    cache = CompilerCache(store, DerivedStoreReader(root))

    def stage(offset: int):  # type: ignore[no-untyped-def]
        allocations = {
            slot: NoteId.parse(f"{index + offset:08d}-0000-4000-8000-{index + offset:012d}")
            for index, slot in enumerate(slots, start=1)
        }
        rendered = render_draft(snapshot, decisions, allocations)
        assert isinstance(rendered, Ok)
        coverage = validate_lineage(snapshot, rendered.value)
        assert isinstance(coverage, Ok)
        return stage_compilation(snapshot, rendered.value, coverage.value, cache, decisions=decisions)

    first = stage(0)
    second = stage(1)
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert second.value.version is not None and second.value.version.revision_number == 2
    loaded = load_compiler_draft(cache, second.value.version.proposal_id, 2)
    assert isinstance(loaded, Ok)
    assert loaded.value.envelope.previous_version_digest == first.value.version.digest
    first_loaded = load_compiler_draft(cache, first.value.version.proposal_id, 1)
    assert isinstance(first_loaded, Ok)
    assert first_loaded.value.envelope.previous_version_digest is None
