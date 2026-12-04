from __future__ import annotations

import pytest

from knot_base.domain.changes import (
    Archive,
    ChangeSet,
    Create,
    EvidenceMapping,
    IdMigration,
    Move,
    PublishMetadata,
    Replace,
    changeset_digest,
    operation_digest,
    permission_scope,
    revision_digest,
)
from knot_base.domain.identity import (
    BlobKey,
    ContentHash,
    NoteId,
    ProposalId,
    Revision,
    SourceId,
    VaultRelativePath,
)
from knot_base.domain.records import BlobRef, ByteSpan, EvidenceRef, SectionLabel
from knot_base.domain.results import Issue

NOTE = NoteId.parse("65f2f872-b9f1-4e31-81d1-51328562b089")
OTHER_NOTE = NoteId.parse("cb65b527-e1a0-4717-ad71-0791a24870eb")
SOURCE_HASH = ContentHash.of_bytes(b"source")
POLICY = ContentHash.of_bytes(b"policy")
GIT_HEAD = "d2137a6" + "0" * 33


def blob(text: bytes = b"new body", key: str = "blob-1") -> BlobRef:
    return BlobRef(BlobKey(key), ContentHash.of_bytes(text), len(text))


def create(target: str = "Out.md", note_id: NoteId = NOTE, text: bytes = b"new body") -> Create:
    return Create(
        artifact="note",
        target=VaultRelativePath(target),
        blob=blob(text),
        note_id=note_id,
    )


def evidence_mapping(reason: str | None = None) -> EvidenceMapping:
    return EvidenceMapping(
        evidence=EvidenceRef(SourceId("source-1"), SOURCE_HASH, ByteSpan(0, 6)),
        output_path=VaultRelativePath("Out.md"),
        output_locator=ByteSpan(0, 8),
        disposition="preserved",
        omission_reason=reason,
    )


def make_change(**overrides: object) -> ChangeSet:
    values: dict[str, object] = {
        "schema_version": 1,
        "proposal_id": ProposalId("proposal-1"),
        "revision_number": 1,
        "base_revision": Revision("base-revision"),
        "git_head": GIT_HEAD,
        "policy_digest": POLICY,
        "operations": (create(),),
        "evidence_mappings": (evidence_mapping(),),
        "issues": (),
    }
    values.update(overrides)
    return ChangeSet(**values)  # type: ignore[arg-type]


def test_golden_v1_operation_and_changeset_digests() -> None:
    assert operation_digest(create()).value == (
        "40aa24fcf5dea7469f67f28f43dd79e55634d63ef5ac67e124cbfaf62fea6c4c"
    )
    assert changeset_digest(make_change()).value == (
        "5a220222eec3f1a9d906d906b715a907372cd8c907862b0a5a2d361d73f683e8"
    )


def test_raw_bytes_change_the_digest() -> None:
    lf = make_change(operations=(create(text=b"a\nb"),))
    crlf = make_change(operations=(create(text=b"a\r\nb"),))
    assert changeset_digest(lf) != changeset_digest(crlf)


def test_mapping_order_is_stable_but_operation_order_is_preserved() -> None:
    first = evidence_mapping()
    second = EvidenceMapping(
        evidence=EvidenceRef(SourceId("source-2"), SOURCE_HASH, SectionLabel("Methods")),
        output_path=VaultRelativePath("Out.md"),
        output_locator=SectionLabel("Methods"),
        disposition="preserved",
    )
    forward = make_change(evidence_mappings=(first, second))
    reverse = make_change(evidence_mappings=(second, first))
    assert changeset_digest(forward) == changeset_digest(reverse)

    one = create("One.md", NOTE)
    two = create("Two.md", OTHER_NOTE)
    assert changeset_digest(make_change(operations=(one, two))) != changeset_digest(
        make_change(operations=(two, one))
    )


def test_omission_reason_is_part_of_the_reviewed_digest() -> None:
    one = EvidenceMapping(
        evidence=EvidenceRef(SourceId("source-1"), SOURCE_HASH, ByteSpan(0, 6)),
        output_path=None,
        output_locator=None,
        disposition="omitted",
        omission_reason="duplicate of section 1",
    )
    two = EvidenceMapping(
        evidence=EvidenceRef(SourceId("source-1"), SOURCE_HASH, ByteSpan(0, 6)),
        output_path=None,
        output_locator=None,
        disposition="omitted",
        omission_reason="covered by another note",
    )
    assert changeset_digest(make_change(evidence_mappings=(one,))) != changeset_digest(
        make_change(evidence_mappings=(two,))
    )


def test_omitted_evidence_requires_a_reason_and_no_output() -> None:
    with pytest.raises(ValueError):
        EvidenceMapping(
            evidence=EvidenceRef(SourceId("source-1"), SOURCE_HASH, ByteSpan(0, 6)),
            output_path=None,
            output_locator=None,
            disposition="omitted",
            omission_reason=" ",
        )
    with pytest.raises(ValueError):
        EvidenceMapping(
            evidence=EvidenceRef(SourceId("source-1"), SOURCE_HASH, ByteSpan(0, 6)),
            output_path=VaultRelativePath("Out.md"),
            output_locator=ByteSpan(0, 6),
            disposition="omitted",
            omission_reason="reason",
        )


def test_duplicate_and_case_folded_destinations_are_rejected() -> None:
    with pytest.raises(ValueError):
        make_change(operations=(create("Same.md"), create("Same.md", OTHER_NOTE)))
    with pytest.raises(ValueError):
        make_change(operations=(create("Same.md"), create("same.md", OTHER_NOTE)))


def test_source_and_destination_overlap_is_rejected() -> None:
    move = Move(
        artifact="note",
        source=VaultRelativePath("A.md"),
        source_hash=ContentHash.of_bytes(b"a"),
        source_note_id=NOTE,
        target=VaultRelativePath("B.md"),
    )
    replace = Replace(
        artifact="note",
        target=VaultRelativePath("A.md"),
        expected_hash=ContentHash.of_bytes(b"a"),
        expected_note_id=NOTE,
        blob=blob(b"b"),
    )
    with pytest.raises(ValueError):
        make_change(operations=(move, replace))


def test_note_replacement_requires_a_stable_identity_or_reviewed_migration() -> None:
    with pytest.raises(ValueError):
        Replace(
            artifact="note",
            target=VaultRelativePath("A.md"),
            expected_hash=ContentHash.of_bytes(b"a"),
            expected_note_id=None,
            blob=blob(b"b"),
        )
    with pytest.raises(ValueError):
        Replace(
            artifact="note",
            target=VaultRelativePath("A.md"),
            expected_hash=ContentHash.of_bytes(b"a"),
            expected_note_id=OTHER_NOTE,
            blob=blob(b"b"),
            id_migration=IdMigration(NOTE, OTHER_NOTE),
        )
    valid = Replace(
        artifact="note",
        target=VaultRelativePath("A.md"),
        expected_hash=ContentHash.of_bytes(b"a"),
        expected_note_id=NOTE,
        blob=blob(b"b"),
        id_migration=IdMigration(NOTE, OTHER_NOTE),
    )
    assert valid.id_migration is not None


def test_metadata_is_reserved_to_the_knowledge_directory() -> None:
    with pytest.raises(ValueError):
        make_change(
            operations=(PublishMetadata(target=VaultRelativePath("policy.json"), blob=blob(b"{}")),)
        )
    valid = make_change(
        operations=(PublishMetadata(target=VaultRelativePath(".knowledge/policy.json"), blob=blob(b"{}")),)
    )
    assert permission_scope(valid) == ("metadata",)


def test_empty_sets_and_limits_are_enforced() -> None:
    with pytest.raises(ValueError):
        make_change(operations=())
    with pytest.raises(ValueError):
        make_change(
            operations=tuple(create(f"Note-{index}.md", NOTE) for index in range(1001))
        )
    with pytest.raises(ValueError):
        make_change(
            evidence_mappings=tuple(evidence_mapping() for _ in range(10001))
        )


def test_manifest_size_limit_is_enforced() -> None:
    huge = SectionLabel("x" * 4000)
    mappings = tuple(
        EvidenceMapping(
            evidence=EvidenceRef(SourceId(f"source-{index}"), SOURCE_HASH, huge),
            output_path=VaultRelativePath("Out.md"),
            output_locator=huge,
            disposition="preserved",
        )
        for index in range(400)
    )
    with pytest.raises(ValueError):
        make_change(evidence_mappings=mappings)


def test_archive_and_move_require_source_identity() -> None:
    with pytest.raises(ValueError):
        Archive(
            artifact="note",
            source=VaultRelativePath("A.md"),
            source_hash=ContentHash.of_bytes(b"a"),
            source_note_id=None,
            target=VaultRelativePath("Archive/A.md"),
        )
    archive = Archive(
        artifact="note",
        source=VaultRelativePath("A.md"),
        source_hash=ContentHash.of_bytes(b"a"),
        source_note_id=NOTE,
        target=VaultRelativePath(".knowledge/originals/A.md"),
    )
    change = make_change(operations=(archive,))
    assert changeset_digest(change).value != ""


def test_revision_digest_is_order_independent() -> None:
    one = (VaultRelativePath("A.md"), ContentHash.of_bytes(b"a"))
    two = (VaultRelativePath("B.md"), ContentHash.of_bytes(b"b"))
    assert revision_digest((one, two), "vault") == revision_digest((two, one), "vault")
    assert revision_digest((one, two), "vault") != revision_digest((one,), "vault")
    assert revision_digest((one,), "scope-a") != revision_digest((one,), "scope-b")


def test_blocking_issue_is_preserved_in_digest() -> None:
    change = make_change(issues=(Issue("LOSSY", "blocking", "Out.md"),))
    assert changeset_digest(change).value != changeset_digest(make_change()).value
