from __future__ import annotations

import dataclasses

from tests.review_support import blob_for, build_fixture, note_effect

from knot_base.application.proposal_validation import validate_proposal
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.results import Err, Ok
from knot_base.domain.reviewed_changes import FileEffect, make_operation


def test_valid_change_is_revalidated_exactly() -> None:
    fixture = build_fixture()
    validated = validate_proposal(fixture.change(), fixture.session())
    assert isinstance(validated, Ok), validated
    assert "coverage" not in validated.value.checks
    assert any(ack.startswith("delete:") for ack in validated.value.acknowledgements)
    assert len(validated.value.postimages) >= 4
    assert len(validated.value.preimages) >= 2


def test_any_binding_drift_blocks_before_effects() -> None:
    fixture = build_fixture()
    change = fixture.change()
    for field, value in (
        ("git_head", "d" * 40),
        ("base_revision", "d" * 64),
        ("policy_digest", ContentHash.of_bytes(b"other")),
        ("inventory_digest", ContentHash.of_bytes(b"other")),
        ("retrieval_generation", "other"),
    ):
        drifted = dataclasses.replace(change, **{field: value})
        assert isinstance(validate_proposal(drifted, fixture.session()), Err)
    drifted = dataclasses.replace(change, checkout=dataclasses.replace(change.checkout, device=99))
    assert isinstance(validate_proposal(drifted, fixture.session()), Err)


def test_new_broken_links_and_lost_rich_content_require_acknowledgement() -> None:
    from tests.review_support import blob_for, note_effect

    from knot_base.domain.identity import VaultRelativePath
    from knot_base.domain.reviewed_changes import make_operation

    fixture = build_fixture()
    note_a = NoteId.parse("11111111-1111-4111-8111-111111111111")
    broken = b"---\nid: 11111111-1111-4111-8111-111111111111\n---\n[[does-not-exist]] [[other]]\n"
    blob = blob_for(broken)
    operation = make_operation(
        "operator:fixture",
        ordinal=0,
        kind="EDIT",
        artifact="note",
        target=VaultRelativePath("notes/a.md"),
        before=note_effect("notes/a.md", note_a, fixture.files["notes/a.md"]),
        after=note_effect("notes/a.md", note_a, broken),
        blob=blob,
        note_id=note_a,
    )
    updated = dataclasses.replace(
        fixture,
        operations=(operation,),
        blobs={**fixture.blobs, str(blob.key): broken},
        session_paths=(VaultRelativePath("notes/a.md"), VaultRelativePath("notes/other.md")),
    )
    validated = validate_proposal(updated.change(), updated.session())
    assert isinstance(validated, Ok)
    assert "link:notes/a.md:does-not-exist" in validated.value.acknowledgements
    assert "link:notes/a.md:other" not in validated.value.acknowledgements

    rich_before = b"---\nid: 22222222-2222-4222-8222-222222222222\n---\n| A | B |\n|---|---|\n"
    rich_after = b"---\nid: 22222222-2222-4222-8222-222222222222\n---\nno table\n"
    rich_blob = blob_for(rich_after)
    rich_op = make_operation(
        "operator:fixture",
        ordinal=0,
        kind="EDIT",
        artifact="note",
        target=VaultRelativePath("notes/rich.md"),
        before=note_effect("notes/rich.md", NoteId.parse("22222222-2222-4222-8222-222222222222"), rich_before),
        after=note_effect("notes/rich.md", NoteId.parse("22222222-2222-4222-8222-222222222222"), rich_after),
        blob=rich_blob,
        note_id=NoteId.parse("22222222-2222-4222-8222-222222222222"),
    )
    rich_fixture = dataclasses.replace(
        fixture,
        files={**fixture.files, "notes/rich.md": rich_before},
        blobs={**fixture.blobs, str(rich_blob.key): rich_after},
        operations=(rich_op,),
    )
    rich_validated = validate_proposal(rich_fixture.change(), rich_fixture.session())
    assert isinstance(rich_validated, Ok)
    assert "rich:table:missing" in rich_validated.value.acknowledgements


def test_changed_attachment_hash_blocks() -> None:
    fixture = build_fixture()
    asset = FileEffect(
        VaultRelativePath("assets/diagram.png"),
        "attachment",
        None,
        ContentHash.of_bytes(b"asset-bytes"),
        11,
    )
    change = dataclasses.replace(fixture.change(), assets=(asset,))
    files = dict(fixture.files)
    files["assets/diagram.png"] = b"asset-bytes"
    healthy = dataclasses.replace(fixture, files=files)
    assert isinstance(validate_proposal(change, healthy.session()), Ok)
    files["assets/diagram.png"] = b"changed"
    assert isinstance(validate_proposal(change, dataclasses.replace(fixture, files=files).session()), Err)


def test_changed_source_and_destination_conflict_block() -> None:
    fixture = build_fixture()
    changed_files = dict(fixture.files)
    changed_files["notes/a.md"] = b"---\nid: 11111111-1111-4111-8111-111111111111\n---\nchanged\n"
    drifted = dataclasses.replace(fixture, files=changed_files)
    assert isinstance(validate_proposal(fixture.change(), drifted.session()), Err)
    conflict_files = dict(fixture.files)
    conflict_files["notes/b.md"] = b"existing\n"
    conflict = dataclasses.replace(fixture, files=conflict_files)
    assert isinstance(validate_proposal(fixture.change(), conflict.session()), Err)


def test_duplicate_identity_and_unretained_delete_block() -> None:
    fixture = build_fixture()
    duplicate = dataclasses.replace(
        fixture,
        note_ids=(
            *fixture.note_ids,
            (VaultRelativePath("notes/other.md"), NoteId.parse("22222222-2222-4222-8222-222222222222")),
        ),
    )
    assert isinstance(validate_proposal(fixture.change(), duplicate.session()), Err)
    no_original = {key: value for key, value in fixture.files.items() if not key.startswith(".knowledge/originals")}
    assert isinstance(
        validate_proposal(fixture.change(), dataclasses.replace(fixture, files=no_original).session()),
        Err,
    )


def test_conflict_markers_and_malformed_frontmatter_block() -> None:
    fixture = build_fixture()
    note_a = NoteId.parse("11111111-1111-4111-8111-111111111111")
    bad = b"---\nid: 11111111-1111-4111-8111-111111111111\n---\n<<<<<<< HEAD\n"
    blob = blob_for(bad)
    operation = make_operation(
        "operator:fixture",
        ordinal=0,
        kind="EDIT",
        artifact="note",
        target=VaultRelativePath("notes/a.md"),
        before=note_effect("notes/a.md", note_a, fixture.files["notes/a.md"]),
        after=note_effect("notes/a.md", note_a, bad),
        blob=blob,
        note_id=note_a,
    )
    updated = dataclasses.replace(
        fixture,
        operations=(operation,),
        blobs={**fixture.blobs, str(blob.key): bad},
    )
    assert isinstance(validate_proposal(updated.change(), updated.session()), Err)
