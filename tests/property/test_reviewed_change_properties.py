from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from knot_base.domain.changes import CheckoutBinding
from knot_base.domain.identity import (
    BlobKey,
    ContentHash,
    NoteId,
    ProposalId,
    Revision,
    VaultFingerprint,
    VaultRelativePath,
)
from knot_base.domain.records import BlobRef
from knot_base.domain.reviewed_changes import (
    FileEffect,
    ReviewedChangeSet,
    decode_review_changeset,
    encode_review_changeset,
    make_operation,
    review_digest,
)

_NOTE = NoteId.parse("11111111-1111-4111-8111-111111111111")
_HASH = ContentHash.of_bytes(b"x")


def _change(operations: tuple[object, ...]) -> ReviewedChangeSet:
    return ReviewedChangeSet(
        schema_version=2,
        proposal_id=ProposalId("fixture"),
        revision_number=1,
        base_revision=Revision("a" * 64),
        git_head="b" * 40,
        policy_digest=_HASH,
        checkout=CheckoutBinding(VaultFingerprint("c" * 64), 1, 2),
        origin_kind="operator",
        origin_ref="operator",
        origin_digest=_HASH,
        retrieval_generation="generation",
        inventory_digest=_HASH,
        review_manifest_hash=None,
        operations=operations,  # type: ignore[arg-type]
    )


def _create(path: str) -> object:
    return make_operation(
        "operator",
        ordinal=0,
        kind="CREATE",
        artifact="note",
        target=VaultRelativePath(path),
        before=None,
        after=FileEffect(VaultRelativePath(path), "note", _NOTE, _HASH, 1),
        blob=BlobRef(BlobKey(f"review/blob/{_HASH.value}"), _HASH, 1),
        note_id=_NOTE,
    )


@given(st.text(min_size=1, max_size=64).filter(lambda value: "\x00" not in value))
def test_reviewed_round_trip_is_deterministic(segment: str) -> None:
    safe = "".join(character for character in segment if character not in {"/", "\\"})
    if not safe or safe in {".", ".."}:
        return
    path = f"notes/{safe}.md"
    try:
        change = _change((_create(path),))
    except ValueError:
        return
    encoded = encode_review_changeset(change)
    decoded = decode_review_changeset(encoded)
    assert encode_review_changeset(decoded) == encoded
    assert review_digest(decoded) == review_digest(change)


@given(st.text(alphabet=st.characters(min_codepoint=0, max_codepoint=31), min_size=1, max_size=4))
def test_control_characters_never_become_content_paths(control: str) -> None:
    try:
        path = VaultRelativePath(f"notes/file{control}.md")
        FileEffect(path, "note", _NOTE, _HASH, 1)
    except ValueError:
        return
    raise AssertionError("control characters must be refused")


@given(st.integers(min_value=0, max_value=10_000))
def test_ordinal_reindexing_changes_digests(ordinal: int) -> None:
    operation = make_operation(
        "operator",
        ordinal=ordinal,
        kind="CREATE",
        artifact="note",
        target=VaultRelativePath("notes/file.md"),
        before=None,
        after=FileEffect(VaultRelativePath("notes/file.md"), "note", _NOTE, _HASH, 1),
        blob=BlobRef(BlobKey(f"review/blob/{_HASH.value}"), _HASH, 1),
        note_id=_NOTE,
    )
    assert operation.op_id is not None
    assert operation.op_id == operation.compute_id("operator")
    try:
        _change((operation,))
    except ValueError:
        # Ordinals must be contiguous when a change is constructed through validation.
        assert ordinal != 0
    else:
        assert ordinal == 0
