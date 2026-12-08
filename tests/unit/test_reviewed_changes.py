from __future__ import annotations

import json

import pytest

from knot_base.domain.changes import CheckoutBinding, IdMigration
from knot_base.domain.identity import (
    BlobKey,
    ContentHash,
    NoteId,
    ProposalId,
    Revision,
    VaultFingerprint,
    VaultRelativePath,
)
from knot_base.domain.records import BlobRef, ByteSpan
from knot_base.domain.results import Issue
from knot_base.domain.reviewed_changes import (
    FileEffect,
    ReviewedChangeSet,
    ReviewedOperation,
    decode_review_changeset,
    encode_review_changeset,
    make_operation,
    review_digest,
    review_scope,
)


def _note_id(index: int) -> NoteId:
    return NoteId.parse(f"{index:08d}-0000-4000-8000-{index:012d}")


def _hash(seed: str) -> ContentHash:
    return ContentHash.of_bytes(seed.encode())


def _blob(seed: str, size: int = 4) -> BlobRef:
    digest = _hash(seed)
    return BlobRef(BlobKey(f"compiler/blob/{digest.value}"), digest, size)


def _note(path: str, index: int, seed: str, size: int = 4) -> FileEffect:
    return FileEffect(VaultRelativePath(path), "note", _note_id(index), _hash(seed), size)


def _change(operations: tuple[ReviewedOperation, ...], **overrides: object) -> ReviewedChangeSet:
    values: dict[str, object] = {
        "schema_version": 2,
        "proposal_id": ProposalId("review-fixture"),
        "revision_number": 1,
        "base_revision": Revision("a" * 64),
        "git_head": "b" * 40,
        "policy_digest": _hash("policy"),
        "checkout": CheckoutBinding(VaultFingerprint("c" * 64), 1, 2),
        "origin_kind": "compiler",
        "origin_ref": "compiler-fixture",
        "origin_digest": _hash("origin"),
        "retrieval_generation": "generation",
        "inventory_digest": _hash("inventory"),
        "review_manifest_hash": _hash("manifest"),
        "operations": operations,
        "issues": (Issue("COMPILER_ASSET_UNVERIFIED", "warning", "attachments/file.bin"),),
        "risks": ("opaque attachment bytes are unverified",),
    }
    values.update(overrides)
    return ReviewedChangeSet(**values)  # type: ignore[arg-type]


def _all_operations() -> tuple[ReviewedOperation, ...]:
    return (
        make_operation(
            "compiler-fixture",
            ordinal=0,
            kind="CREATE",
            artifact="note",
            target=VaultRelativePath("notes/new.md"),
            before=None,
            after=_note("notes/new.md", 1, "created"),
            blob=_blob("created"),
            note_id=_note_id(1),
        ),
        make_operation(
            "compiler-fixture",
            ordinal=1,
            kind="EDIT",
            artifact="note",
            target=VaultRelativePath("notes/edit.md"),
            before=_note("notes/edit.md", 2, "before-edit"),
            after=_note("notes/edit.md", 2, "after-edit"),
            blob=_blob("after-edit"),
            note_id=_note_id(2),
        ),
        make_operation(
            "compiler-fixture",
            ordinal=2,
            kind="MOVE",
            artifact="note",
            target=VaultRelativePath("notes/move-b.md"),
            before=_note("notes/move-a.md", 3, "move"),
            after=_note("notes/move-b.md", 3, "move"),
            source_path=VaultRelativePath("notes/move-a.md"),
            note_id=_note_id(3),
        ),
        make_operation(
            "compiler-fixture",
            ordinal=3,
            kind="ARCHIVE",
            artifact="note",
            target=VaultRelativePath(".knowledge/archive/arch.md"),
            before=_note("notes/arch.md", 4, "archive"),
            after=_note(".knowledge/archive/arch.md", 4, "archive"),
            source_path=VaultRelativePath("notes/arch.md"),
            note_id=_note_id(4),
        ),
        make_operation(
            "compiler-fixture",
            ordinal=4,
            kind="DELETE",
            artifact="note",
            target=VaultRelativePath("notes/delete.md"),
            before=_note("notes/delete.md", 5, "delete"),
            after=None,
            destructive=True,
            note_id=_note_id(5),
        ),
        make_operation(
            "compiler-fixture",
            ordinal=5,
            kind="RELINK",
            artifact="note",
            target=VaultRelativePath("notes/link.md"),
            before=_note("notes/link.md", 6, "before-link"),
            after=_note("notes/link.md", 6, "after-link"),
            blob=_blob("after-link"),
            note_id=_note_id(6),
            link_spans=(ByteSpan(3, 17),),
        ),
        make_operation(
            "compiler-fixture",
            ordinal=6,
            kind="ATTACH",
            artifact="attachment",
            target=VaultRelativePath("attachments/file.bin"),
            before=None,
            after=FileEffect(VaultRelativePath("attachments/file.bin"), "attachment", None, _hash("asset"), 4),
            blob=_blob("asset"),
        ),
        make_operation(
            "compiler-fixture",
            ordinal=7,
            kind="PUBLISH_METADATA",
            artifact="metadata",
            target=VaultRelativePath(".knowledge/claims/claim.json"),
            before=None,
            after=FileEffect(
                VaultRelativePath(".knowledge/claims/claim.json"),
                "metadata",
                None,
                _hash("metadata"),
                4,
            ),
            blob=_blob("metadata"),
        ),
    )


def test_all_operation_variants_round_trip() -> None:
    change = _change(_all_operations())
    decoded = decode_review_changeset(encode_review_changeset(change))
    assert decoded == change
    assert review_digest(decoded) == review_digest(change)
    assert review_scope(change) == tuple(sorted(review_scope(change)))
    assert len(review_scope(change)) == 10


def _reindexed(operations: tuple[ReviewedOperation, ...]) -> tuple[ReviewedOperation, ...]:
    result: list[ReviewedOperation] = []
    for index, operation in enumerate(operations):
        result.append(
            make_operation(
                "compiler-fixture",
                ordinal=index,
                kind=operation.kind,
                artifact=operation.artifact,
                target=operation.target,
                before=operation.before,
                after=operation.after,
                blob=operation.blob,
                note_id=operation.note_id,
                source_path=operation.source_path,
                id_migration=operation.id_migration,
                link_spans=operation.link_spans,
                destructive=operation.destructive,
            )
        )
    return tuple(result)


def test_digest_changes_for_order_uuid_hash_or_checkout() -> None:
    change = _change(_all_operations())
    base = review_digest(change)
    reordered = _change(_reindexed(tuple(reversed(_all_operations()))))
    assert review_digest(reordered) != base
    migrated = make_operation(
        "compiler-fixture",
        ordinal=1,
        kind="EDIT",
        artifact="note",
        target=VaultRelativePath("notes/edit.md"),
        before=_note("notes/edit.md", 2, "before-edit"),
        after=_note("notes/edit.md", 9, "after-edit"),
        blob=_blob("after-edit"),
        note_id=_note_id(9),
        id_migration=IdMigration(_note_id(2), _note_id(9)),
    )
    operations = list(_all_operations())
    operations[1] = migrated
    assert review_digest(_change(tuple(operations))) != base
    other_checkout = CheckoutBinding(VaultFingerprint("d" * 64), 1, 2)
    assert review_digest(_change(_all_operations(), checkout=other_checkout)) != base


def test_overlapping_and_prefix_paths_are_refused() -> None:
    with pytest.raises(ValueError):
        _change(
            (
                make_operation(
                    "compiler-fixture",
                    ordinal=0,
                    kind="CREATE",
                    artifact="note",
                    target=VaultRelativePath("notes/a.md"),
                    before=None,
                    after=_note("notes/a.md", 1, "a"),
                    blob=_blob("a"),
                    note_id=_note_id(1),
                ),
                make_operation(
                    "compiler-fixture",
                    ordinal=1,
                    kind="EDIT",
                    artifact="note",
                    target=VaultRelativePath("notes/a.md"),
                    before=_note("notes/a.md", 2, "b"),
                    after=_note("notes/a.md", 2, "c"),
                    blob=_blob("c"),
                    note_id=_note_id(2),
                ),
            )
        )
    with pytest.raises(ValueError):
        _change(
            (
                make_operation(
                    "compiler-fixture",
                    ordinal=0,
                    kind="CREATE",
                    artifact="note",
                    target=VaultRelativePath("notes"),
                    before=None,
                    after=_note("notes", 1, "a"),
                    blob=_blob("a"),
                    note_id=_note_id(1),
                ),
                make_operation(
                    "compiler-fixture",
                    ordinal=1,
                    kind="CREATE",
                    artifact="note",
                    target=VaultRelativePath("notes/child.md"),
                    before=None,
                    after=_note("notes/child.md", 2, "b"),
                    blob=_blob("b"),
                    note_id=_note_id(2),
                ),
            )
        )


def test_delete_requires_explicit_destructive_flag() -> None:
    with pytest.raises(ValueError):
        make_operation(
            "compiler-fixture",
            ordinal=0,
            kind="DELETE",
            artifact="note",
            target=VaultRelativePath("notes/gone.md"),
            before=_note("notes/gone.md", 1, "gone"),
            after=None,
            note_id=_note_id(1),
        )


def test_hidden_namespaces_are_limited_to_knowledge() -> None:
    with pytest.raises(ValueError):
        FileEffect(VaultRelativePath(".obsidian/config.json"), "attachment", None, _hash("x"), 1)
    FileEffect(VaultRelativePath(".knowledge/originals/x"), "original", None, _hash("x"), 1)


def test_decode_refuses_unknown_fields_duplicates_and_bad_types() -> None:
    payload = json.loads(encode_review_changeset(_change(_all_operations())))
    payload["surprise"] = True
    with pytest.raises(ValueError):
        decode_review_changeset(json.dumps(payload).encode())
    payload = json.loads(encode_review_changeset(_change(_all_operations())))
    payload["operations"][0]["ordinal"] = "zero"
    with pytest.raises(ValueError):
        decode_review_changeset(json.dumps(payload).encode())
    payload = json.loads(encode_review_changeset(_change(_all_operations())))
    payload["operations"][0]["kind"] = "EXECUTE"
    payload["operations"][0]["after"]["path"] = "../../etc/passwd"
    with pytest.raises(ValueError):
        decode_review_changeset(json.dumps(payload).encode())
