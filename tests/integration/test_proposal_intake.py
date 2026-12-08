from __future__ import annotations

import json
from pathlib import Path

from tests.compiler_support import EmptySearch, snapshot_for

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader
from knot_base.application.compiler_cache import CompilerCache
from knot_base.application.compiler_decisions import decide_topics
from knot_base.application.compiler_draft import stage_compilation
from knot_base.application.compiler_lineage import validate_lineage
from knot_base.application.compiler_render import render_draft
from knot_base.application.compiler_retrieval import gather_grounded_topics
from knot_base.application.proposal_intake import (
    ReviewBaseline,
    ReviewReaders,
    ReviewSelectors,
    load_review_origin,
)
from knot_base.domain.changes import CheckoutBinding
from knot_base.domain.compilation import CompilationLimits
from knot_base.domain.identity import (
    CacheKey,
    ContentHash,
    NoteId,
    Revision,
    VaultFingerprint,
)
from knot_base.domain.results import Err, Error, Ok
from knot_base.runtime.safe_read import open_root, read_regular, read_selected_file


def _baseline() -> ReviewBaseline:
    return ReviewBaseline(
        base_revision=Revision("a" * 64),
        git_head="b" * 40,
        policy_digest=ContentHash.of_bytes(b"policy"),
        checkout=CheckoutBinding(VaultFingerprint("c" * 64), 1, 2),
        inventory_digest=ContentHash.of_bytes(b"inventory"),
        retrieval_generation="generation",
    )


def _readers(tmp_path: Path, root: Path | None = None) -> ReviewReaders:
    data = tmp_path / "data"
    store = DerivedStore(data)
    vault = root or tmp_path / "vault"

    def read_vault(path, limit):  # type: ignore[no-untyped-def]
        try:
            with open_root(vault) as root_fd:
                return read_regular(root_fd, path, limit=limit)
        except OSError:
            return Err(Error("IO_FAILURE"))

    def read_selected(path, limit):  # type: ignore[no-untyped-def]
        return read_selected_file(path, limit=limit)

    return ReviewReaders(
        cache=CompilerCache(None, DerivedStoreReader(data)),
        identity_reader=DerivedStoreReader(data),
        _store=store,
        read_vault=read_vault,
        read_selected=read_selected,
    )


def _stage_compiler(tmp_path: Path) -> tuple[Path, object]:
    snapshot = snapshot_for()
    grounded = gather_grounded_topics(snapshot, EmptySearch(snapshot.revision, "g"), CompilationLimits())
    assert isinstance(grounded, Ok)
    decisions = decide_topics(snapshot, grounded.value, limits=CompilationLimits())
    slots = sorted({item.target_slot for item in decisions if item.action == "CREATE" and item.target_slot})
    allocations = {
        slot: NoteId.parse(f"{index:08d}-0000-4000-8000-{index:012d}") for index, slot in enumerate(slots, start=1)
    }
    rendered = render_draft(snapshot, decisions, allocations)
    assert isinstance(rendered, Ok)
    coverage = validate_lineage(snapshot, rendered.value)
    assert isinstance(coverage, Ok)
    data = tmp_path / "data"
    store = DerivedStore(data)
    cache = CompilerCache(store, DerivedStoreReader(data))
    staged = stage_compilation(snapshot, rendered.value, coverage.value, cache, decisions=decisions)
    assert isinstance(staged, Ok)
    return tmp_path, staged.value


def test_compiler_intake_projects_exact_bound_effects(tmp_path: Path) -> None:
    base, outcome = _stage_compiler(tmp_path)
    readers = _readers(base)
    selectors = ReviewSelectors(
        origin="compiler",
        proposal_id=outcome.version.proposal_id,  # type: ignore[union-attr]
        version=outcome.version.revision_number,  # type: ignore[union-attr]
    )
    loaded = load_review_origin(selectors, readers, _baseline())
    assert isinstance(loaded, Ok), loaded
    change = loaded.value.change
    assert change.origin_kind == "compiler"
    assert change.review_manifest_hash is not None
    assert change.retrieval_generation != change.base_revision
    assert any(operation.kind == "EDIT" for operation in change.operations)
    assert any(operation.kind == "CREATE" for operation in change.operations)
    assert all(operation.op_id is not None for operation in change.operations)


def test_compiler_intake_refuses_missing_manifest_binding(tmp_path: Path) -> None:
    base, outcome = _stage_compiler(tmp_path)
    readers = _readers(base)
    selectors = ReviewSelectors(
        origin="compiler",
        proposal_id=outcome.version.proposal_id,  # type: ignore[union-attr]
        version=outcome.version.revision_number,  # type: ignore[union-attr]
    )
    # Corrupt the selected report binding so the producer loader refuses it.
    from knot_base.application.compiler_draft import _head_key

    head = readers.cache.read_pointer(_head_key(outcome.version.proposal_id))  # type: ignore[union-attr]
    assert isinstance(head, Ok) and head.value is not None
    payload = json.loads(json.dumps(head.value))
    payload["versions"][0]["report"] = "0" * 64
    writer = CompilerCache(DerivedStore(base / "data"), DerivedStoreReader(base / "data"))
    assert isinstance(writer.write_pointer(_head_key(outcome.version.proposal_id), payload), Ok)  # type: ignore[union-attr]
    loaded = load_review_origin(selectors, readers, _baseline())
    assert isinstance(loaded, Err)


def _write_note(root: Path, relative: str, content: str) -> bytes:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode())
    return content.encode()


def test_identity_intake_splices_only_the_id_scalar(tmp_path: Path) -> None:
    root = tmp_path / "vault"
    raw = _write_note(root, "notes/a.md", "---\nid: legacy\n---\nbody\n")
    proposed = NoteId.parse("22222222-2222-4222-8222-222222222222")
    digest = ContentHash.of_bytes(b"inventory").value
    payload = {
        "schema_version": 1,
        "inventory_digest": digest,
        "base_git_head": "b" * 40,
        "no_apply": True,
        "findings": [],
        "drafts": [
            {
                "draft_id": "d" * 64,
                "path": "notes/a.md",
                "operation": "replace_id",
                "current_id_raw": "legacy",
                "proposed_note_id": str(proposed),
                "insertion_offset": 0,
                "base_note_hash": ContentHash.of_bytes(raw).value,
                "base_inventory_digest": digest,
                "base_git_head": "b" * 40,
            }
        ],
    }
    data = tmp_path / "data"
    store = DerivedStore(data)
    assert isinstance(store.write_json(CacheKey(f"drafts/identities/{digest}/set"), payload, max_bytes=65536), Ok)
    from knot_base.runtime.safe_read import open_root, read_regular, read_selected_file

    def read_vault(path, limit):  # type: ignore[no-untyped-def]
        try:
            with open_root(root) as root_fd:
                return read_regular(root_fd, path, limit=limit)
        except OSError:
            return Err(Error("IO_FAILURE"))

    readers = ReviewReaders(
        cache=CompilerCache(None, DerivedStoreReader(data)),
        identity_reader=DerivedStoreReader(data),
        _store=store,
        read_vault=read_vault,
        read_selected=read_selected_file,
    )
    baseline = _baseline()
    loaded = load_review_origin(ReviewSelectors(origin="identity", draft_set_digest=digest), readers, baseline)
    assert isinstance(loaded, Ok), loaded
    operation = loaded.value.change.operations[0]
    assert operation.kind == "EDIT"
    assert operation.after is not None and operation.after.note_id == proposed
    assert operation.before is not None and operation.before.raw_id == "legacy"
    assert operation.blob is not None
    postimage = store.read_bytes(CacheKey(f"review/blob/{operation.blob.content_hash.value}"), 4096)
    assert isinstance(postimage, Ok) and postimage.value is not None
    assert postimage.value == raw.replace(b"id: legacy", b"id: " + str(proposed).encode())


def test_identity_add_id_inserts_with_frontmatter_style(tmp_path: Path) -> None:
    from knot_base.domain.frontmatter import parse_frontmatter

    root = tmp_path / "vault"
    raw = _write_note(root, "notes/add.md", "---\ntitle: A\n---\nbody\n")
    insertion = parse_frontmatter(raw).frontmatter.insertion_offset
    proposed = NoteId.parse("44444444-4444-4444-8444-444444444444")
    digest = ContentHash.of_bytes(b"inventory-add").value
    payload = {
        "schema_version": 1,
        "inventory_digest": digest,
        "base_git_head": "b" * 40,
        "no_apply": True,
        "findings": [],
        "drafts": [
            {
                "draft_id": "a" * 64,
                "path": "notes/add.md",
                "operation": "add_id",
                "current_id_raw": None,
                "proposed_note_id": str(proposed),
                "insertion_offset": insertion,
                "base_note_hash": ContentHash.of_bytes(raw).value,
                "base_inventory_digest": digest,
                "base_git_head": "b" * 40,
            }
        ],
    }
    data = tmp_path / "data-add"
    store = DerivedStore(data)
    assert isinstance(store.write_json(CacheKey(f"drafts/identities/{digest}/set"), payload, max_bytes=65536), Ok)
    readers = ReviewReaders(
        cache=CompilerCache(None, DerivedStoreReader(data)),
        identity_reader=DerivedStoreReader(data),
        _store=store,
        read_vault=lambda path, limit: (
            Ok((root / path.value).read_bytes()) if (root / path.value).exists() else Err(Error("NOT_FOUND"))
        ),
        read_selected=lambda path, limit: Err(Error("UNAVAILABLE")),
    )
    loaded = load_review_origin(ReviewSelectors(origin="identity", draft_set_digest=digest), readers, _baseline())
    assert isinstance(loaded, Ok), loaded
    operation = loaded.value.change.operations[0]
    assert operation.blob is not None
    postimage = store.read_bytes(CacheKey(f"review/blob/{operation.blob.content_hash.value}"), 4096)
    assert isinstance(postimage, Ok) and postimage.value is not None
    assert b"id: " + str(proposed).encode() in postimage.value
    assert postimage.value.count(b"---") >= 2


def test_operator_manifest_requires_the_current_baseline(tmp_path: Path) -> None:
    root = tmp_path / "vault"
    note = _write_note(
        root,
        "notes/delete.md",
        "---\nid: 33333333-3333-4333-8333-333333333333\n---\nbody\n",
    )
    source = tmp_path / "asset.bin"
    source.write_bytes(b"asset")
    manifest = {
        "schema_version": 1,
        "base_revision": "a" * 64,
        "git_head": "b" * 40,
        "policy_digest": ContentHash.of_bytes(b"policy").value,
        "inventory_digest": ContentHash.of_bytes(b"inventory").value,
        "operations": [
            {"kind": "ATTACH", "target": "attachments/asset.bin", "input": str(source)},
            {"kind": "DELETE", "target": "notes/delete.md"},
        ],
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    readers = _readers(tmp_path, root)
    loaded = load_review_origin(
        ReviewSelectors(origin="operator", manifest_bytes=manifest_path.read_bytes()), readers, _baseline()
    )
    assert isinstance(loaded, Ok), loaded
    kinds = [operation.kind for operation in loaded.value.change.operations]
    assert kinds == ["ATTACH", "DELETE"]
    assert loaded.value.change.operations[1].destructive is True
    stale = _baseline()
    stale = type(stale)(
        base_revision=Revision("d" * 64),
        git_head=stale.git_head,
        policy_digest=stale.policy_digest,
        checkout=stale.checkout,
        inventory_digest=stale.inventory_digest,
        retrieval_generation=stale.retrieval_generation,
    )
    refused = load_review_origin(
        ReviewSelectors(origin="operator", manifest_bytes=manifest_path.read_bytes()), readers, stale
    )
    assert isinstance(refused, Err)
    assert note


def test_identity_intake_refuses_git_head_drift(tmp_path: Path) -> None:
    root = tmp_path / "vault"
    raw = _write_note(root, "notes/head.md", "---\nid: legacy\n---\nbody\n")
    proposed = NoteId.parse("55555555-5555-4555-8555-555555555555")
    digest = ContentHash.of_bytes(b"inventory").value
    payload = {
        "schema_version": 1,
        "inventory_digest": digest,
        "base_git_head": "b" * 40,
        "no_apply": True,
        "findings": [],
        "drafts": [
            {
                "draft_id": "d" * 64,
                "path": "notes/head.md",
                "operation": "replace_id",
                "current_id_raw": "legacy",
                "proposed_note_id": str(proposed),
                "insertion_offset": 0,
                "base_note_hash": ContentHash.of_bytes(raw).value,
                "base_inventory_digest": digest,
                "base_git_head": "b" * 40,
            }
        ],
    }
    data = tmp_path / "data"
    store = DerivedStore(data)
    assert isinstance(store.write_json(CacheKey(f"drafts/identities/{digest}/set"), payload, max_bytes=65536), Ok)
    readers = _readers(tmp_path, root)
    moved = ReviewBaseline(
        base_revision=Revision("a" * 64),
        git_head="c" * 40,
        policy_digest=ContentHash.of_bytes(b"policy"),
        checkout=CheckoutBinding(VaultFingerprint("c" * 64), 1, 2),
        inventory_digest=ContentHash.of_bytes(b"inventory"),
        retrieval_generation="generation",
    )
    refused = load_review_origin(ReviewSelectors(origin="identity", draft_set_digest=digest), readers, moved)
    assert isinstance(refused, Err)
    assert refused.error.code == "STALE_REVISION"
