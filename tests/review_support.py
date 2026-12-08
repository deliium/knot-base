from __future__ import annotations

from dataclasses import dataclass

from knot_base.application.proposal_validation import LiveVaultSession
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
from knot_base.domain.results import Ok, Result, err, ok
from knot_base.domain.reviewed_changes import (
    FileEffect,
    ReviewedChangeSet,
    ReviewedOperation,
    make_operation,
)

CHECKOUT = CheckoutBinding(VaultFingerprint("c" * 64), 1, 2)
REVISION = Revision("a" * 64)
GIT_HEAD = "b" * 40
POLICY = ContentHash.of_bytes(b"policy")
INVENTORY = ContentHash.of_bytes(b"inventory")
GENERATION = "generation"


def note_bytes(note_id: NoteId, body: str = "body\n") -> bytes:
    return f"---\nid: {note_id}\n---\n{body}".encode()


def blob_for(content: bytes) -> BlobRef:
    digest = ContentHash.of_bytes(content)
    return BlobRef(BlobKey(f"review/blob/{digest.value}"), digest, len(content))


def note_effect(path: str, note_id: NoteId, content: bytes, size: int | None = None) -> FileEffect:
    return FileEffect(VaultRelativePath(path), "note", note_id, ContentHash.of_bytes(content), size, None)


def file_effect(path: str, artifact: str, content: bytes) -> FileEffect:
    return FileEffect(
        VaultRelativePath(path),
        artifact,  # type: ignore[arg-type]
        None,
        ContentHash.of_bytes(content),
        len(content),
        None,
    )


@dataclass(frozen=True)
class Fixture:
    files: dict[str, bytes]
    blobs: dict[str, bytes]
    note_ids: tuple[tuple[VaultRelativePath, NoteId], ...]
    operations: tuple[ReviewedOperation, ...]
    session_paths: tuple[VaultRelativePath, ...] = ()

    def session(self) -> LiveVaultSession:
        def read(path: VaultRelativePath, limit: int) -> Result[bytes]:
            value = self.files.get(path.value)
            if value is None:
                return err("NOT_FOUND")
            if len(value) > limit:
                return err("INVALID_ARGUMENT")
            return ok(value)

        def read_blob(ref: BlobRef) -> Result[bytes]:
            value = self.blobs.get(str(ref.key))
            if value is None:
                return err("NOT_FOUND")
            return Ok(value)

        return LiveVaultSession(
            checkout=CHECKOUT,
            git_head=GIT_HEAD,
            base_revision=REVISION,
            policy_digest=POLICY,
            inventory_digest=INVENTORY,
            retrieval_generation=GENERATION,
            read=read,
            read_blob=read_blob,
            note_ids=self.note_ids,
            paths=self.session_paths or tuple(VaultRelativePath(path) for path in self.files),
        )

    def change(self, **overrides: object) -> ReviewedChangeSet:
        values: dict[str, object] = {
            "schema_version": 2,
            "proposal_id": ProposalId("fixture-proposal"),
            "revision_number": 1,
            "base_revision": REVISION,
            "git_head": GIT_HEAD,
            "policy_digest": POLICY,
            "checkout": CHECKOUT,
            "origin_kind": "operator",
            "origin_ref": "operator:fixture",
            "origin_digest": ContentHash.of_bytes(b"origin"),
            "retrieval_generation": GENERATION,
            "inventory_digest": INVENTORY,
            "review_manifest_hash": None,
            "operations": self.operations,
        }
        values.update(overrides)
        return ReviewedChangeSet(**values)  # type: ignore[arg-type]


def build_fixture() -> Fixture:
    note_a = NoteId.parse("11111111-1111-4111-8111-111111111111")
    note_b = NoteId.parse("22222222-2222-4222-8222-222222222222")
    note_c = NoteId.parse("33333333-3333-4333-8333-333333333333")
    before_a = note_bytes(note_a, "first line\nold line\n")
    after_a = note_bytes(note_a, "first line\nnew line\n")
    deleted = note_bytes(note_c, "delete me\n")
    created = note_bytes(note_b, "new note\n")
    attachment = b"attachment-bytes"
    metadata = b'{"claim":"fixture"}'
    blob_a = blob_for(after_a)
    blob_created = blob_for(created)
    blob_attachment = blob_for(attachment)
    blob_metadata = blob_for(metadata)
    operations = (
        make_operation(
            "operator:fixture",
            ordinal=0,
            kind="EDIT",
            artifact="note",
            target=VaultRelativePath("notes/a.md"),
            before=note_effect("notes/a.md", note_a, before_a),
            after=note_effect("notes/a.md", note_a, after_a),
            blob=blob_a,
            note_id=note_a,
        ),
        make_operation(
            "operator:fixture",
            ordinal=1,
            kind="CREATE",
            artifact="note",
            target=VaultRelativePath("notes/b.md"),
            before=None,
            after=note_effect("notes/b.md", note_b, created),
            blob=blob_created,
            note_id=note_b,
        ),
        make_operation(
            "operator:fixture",
            ordinal=2,
            kind="DELETE",
            artifact="note",
            target=VaultRelativePath("notes/c.md"),
            before=note_effect("notes/c.md", note_c, deleted),
            after=None,
            note_id=note_c,
            destructive=True,
        ),
        make_operation(
            "operator:fixture",
            ordinal=3,
            kind="ATTACH",
            artifact="attachment",
            target=VaultRelativePath("attachments/file.bin"),
            before=None,
            after=file_effect("attachments/file.bin", "attachment", attachment),
            blob=blob_attachment,
        ),
        make_operation(
            "operator:fixture",
            ordinal=4,
            kind="PUBLISH_METADATA",
            artifact="metadata",
            target=VaultRelativePath(".knowledge/claims/claim.json"),
            before=None,
            after=file_effect(".knowledge/claims/claim.json", "metadata", metadata),
            blob=blob_metadata,
        ),
    )
    files = {
        "notes/a.md": before_a,
        "notes/c.md": deleted,
        f".knowledge/originals/sha256/{ContentHash.of_bytes(deleted).value}": deleted,
    }
    blobs = {
        str(blob_a.key): after_a,
        str(blob_created.key): created,
        str(blob_attachment.key): attachment,
        str(blob_metadata.key): metadata,
    }
    note_ids = (
        (VaultRelativePath("notes/a.md"), note_a),
        (VaultRelativePath("notes/c.md"), note_c),
    )
    return Fixture(files=files, blobs=blobs, note_ids=note_ids, operations=operations)
