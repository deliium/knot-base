"""Immutable proposals, deterministic hashes and the approval boundary."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Literal

from knot_base.domain.identity import (
    BlobKey,
    ContentHash,
    NoteId,
    ProposalId,
    Revision,
    VaultFingerprint,
    VaultRelativePath,
)
from knot_base.domain.records import BlobRef, ByteSpan, EvidenceRef, Locator, SectionLabel
from knot_base.domain.results import Issue, Result

ArtifactKind = Literal["note", "attachment", "original", "metadata"]
Disposition = Literal["preserved", "relocated", "omitted"]

MAX_OPERATIONS = 1000
MAX_MAPPINGS = 10_000
MAX_MANIFEST_BYTES = 1024 * 1024


@dataclass(frozen=True, slots=True)
class IdMigration:
    old_note_id: NoteId
    new_note_id: NoteId

    def __post_init__(self) -> None:
        if self.old_note_id == self.new_note_id:
            raise ValueError("id migration must change the note id")


@dataclass(frozen=True, slots=True)
class Create:
    kind: Literal["create"] = field(default="create", init=False)
    artifact: ArtifactKind = "note"
    target: VaultRelativePath = field(default_factory=lambda: VaultRelativePath("placeholder"))
    blob: BlobRef = field(default_factory=lambda: BlobRef(BlobKey(""), ContentHash("0" * 64), 0))
    note_id: NoteId | None = None

    def __post_init__(self) -> None:
        if self.artifact == "note" and self.note_id is None:
            raise ValueError("new notes require a planned UUID")
        if not self.blob.key:
            raise ValueError("create requires a staged blob")


@dataclass(frozen=True, slots=True)
class Replace:
    kind: Literal["replace"] = field(default="replace", init=False)
    artifact: ArtifactKind = "note"
    target: VaultRelativePath = field(default_factory=lambda: VaultRelativePath("placeholder"))
    expected_hash: ContentHash = field(default_factory=lambda: ContentHash("0" * 64))
    expected_note_id: NoteId | None = None
    blob: BlobRef = field(default_factory=lambda: BlobRef(BlobKey(""), ContentHash("0" * 64), 0))
    id_migration: IdMigration | None = None

    def __post_init__(self) -> None:
        if self.artifact == "note" and self.expected_note_id is None and self.id_migration is None:
            raise ValueError("note replacement requires the expected stable id")
        if self.id_migration is not None and self.expected_note_id != self.id_migration.old_note_id:
            raise ValueError("replacement expected id must be the old migration id")
        if not self.blob.key:
            raise ValueError("replace requires a staged blob")


@dataclass(frozen=True, slots=True)
class Move:
    kind: Literal["move"] = field(default="move", init=False)
    artifact: ArtifactKind = "note"
    source: VaultRelativePath = field(default_factory=lambda: VaultRelativePath("placeholder"))
    source_hash: ContentHash = field(default_factory=lambda: ContentHash("0" * 64))
    source_note_id: NoteId | None = None
    target: VaultRelativePath = field(default_factory=lambda: VaultRelativePath("placeholder"))

    def __post_init__(self) -> None:
        if self.artifact == "note" and self.source_note_id is None:
            raise ValueError("note moves require a stable note id")


@dataclass(frozen=True, slots=True)
class Archive:
    kind: Literal["archive"] = field(default="archive", init=False)
    artifact: ArtifactKind = "note"
    source: VaultRelativePath = field(default_factory=lambda: VaultRelativePath("placeholder"))
    source_hash: ContentHash = field(default_factory=lambda: ContentHash("0" * 64))
    source_note_id: NoteId | None = None
    target: VaultRelativePath = field(default_factory=lambda: VaultRelativePath("placeholder"))

    def __post_init__(self) -> None:
        if self.artifact == "note" and self.source_note_id is None:
            raise ValueError("note archives require a stable note id")


@dataclass(frozen=True, slots=True)
class PublishMetadata:
    kind: Literal["publish_metadata"] = field(default="publish_metadata", init=False)
    artifact: Literal["metadata"] = "metadata"
    target: VaultRelativePath = field(default_factory=lambda: VaultRelativePath(".knowledge/policy.json"))
    expected_hash: ContentHash | None = None
    blob: BlobRef = field(default_factory=lambda: BlobRef(BlobKey(""), ContentHash("0" * 64), 0))

    def __post_init__(self) -> None:
        if not self.target.value.startswith(".knowledge/"):
            raise ValueError("portable metadata must live under .knowledge/")
        if not self.blob.key:
            raise ValueError("metadata publish requires a staged blob")


Operation = Create | Replace | Move | Archive | PublishMetadata


@dataclass(frozen=True, slots=True)
class EvidenceMapping:
    evidence: EvidenceRef
    output_path: VaultRelativePath | None
    output_locator: Locator | None
    disposition: Disposition
    omission_reason: str | None = None

    def __post_init__(self) -> None:
        if self.disposition == "omitted":
            if self.output_path is not None or self.output_locator is not None:
                raise ValueError("omitted evidence must not point at output")
            if not self.omission_reason or not self.omission_reason.strip():
                raise ValueError("omitted evidence requires a reason")
        else:
            if self.output_path is None or self.output_locator is None:
                raise ValueError("preserved or relocated evidence requires an output location")
            if self.omission_reason is not None:
                raise ValueError("non-omitted evidence must not carry an omission reason")


@dataclass(frozen=True, slots=True)
class ProposalVersion:
    proposal_id: ProposalId
    revision_number: int
    digest: ContentHash

    def __post_init__(self) -> None:
        if not self.proposal_id:
            raise ValueError("proposal id is required")
        if self.revision_number < 1:
            raise ValueError("revision number must be positive")


@dataclass(frozen=True, slots=True)
class ChangeSet:
    schema_version: int
    proposal_id: ProposalId
    revision_number: int
    base_revision: Revision
    git_head: str
    policy_digest: ContentHash
    operations: tuple[Operation, ...]
    evidence_mappings: tuple[EvidenceMapping, ...] = ()
    issues: tuple[Issue, ...] = ()

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ValueError("unsupported change schema version")
        if not self.proposal_id:
            raise ValueError("proposal id is required")
        if self.revision_number < 1:
            raise ValueError("revision number must be positive")
        if not self.base_revision:
            raise ValueError("base revision is required")
        if len(self.git_head) not in {40, 64} or any(char not in "0123456789abcdef" for char in self.git_head):
            raise ValueError("git head must be a lowercase hex object id")
        if not self.operations:
            raise ValueError("a change set requires at least one operation")
        if len(self.operations) > MAX_OPERATIONS:
            raise ValueError("too many operations in one change set")
        if len(self.evidence_mappings) > MAX_MAPPINGS:
            raise ValueError("too many evidence mappings in one change set")
        self._validate_operations()
        manifest = _canonical_json(_changeset_projection(self))
        if len(manifest.encode("ascii")) > MAX_MANIFEST_BYTES:
            raise ValueError("change set manifest is too large")

    def _validate_operations(self) -> None:
        destinations: dict[str, str] = {}
        sources: set[str] = set()
        for operation in self.operations:
            if isinstance(operation, (Move, Archive)):
                source = str(operation.source)
                if source.casefold() in sources:
                    raise ValueError("duplicate source path")
                sources.add(source.casefold())
                if operation.artifact == "note" and operation.source_note_id is None:
                    raise ValueError("note moves and archives require a stable note id")
                destination = str(operation.target)
            elif isinstance(operation, (Create, Replace, PublishMetadata)):
                destination = str(operation.target)
                if isinstance(operation, Create):
                    if operation.artifact == "note" and operation.note_id is None:
                        raise ValueError("new notes require a planned UUID")
                    if not operation.blob.key:
                        raise ValueError("create requires a staged blob")
                if isinstance(operation, Replace):
                    if (
                        operation.artifact == "note"
                        and operation.expected_note_id is None
                        and operation.id_migration is None
                    ):
                        raise ValueError("note replacement requires the expected stable id")
                    if (
                        operation.id_migration is not None
                        and operation.expected_note_id != operation.id_migration.old_note_id
                    ):
                        raise ValueError("replacement expected id must be the old migration id")
                    if not operation.blob.key:
                        raise ValueError("replace requires a staged blob")
                if isinstance(operation, PublishMetadata):
                    if not operation.target.value.startswith(".knowledge/"):
                        raise ValueError("portable metadata must live under .knowledge/")
                    if not operation.blob.key:
                        raise ValueError("metadata publish requires a staged blob")
            else:  # pragma: no cover - exhaustive union
                raise ValueError("unknown operation")
            key = destination.casefold()
            if key in destinations:
                raise ValueError("duplicate or case-folded destination")
            destinations[key] = operation.kind
        overlap = set(destinations) & sources
        if overlap:
            raise ValueError("a path cannot be both a source and a destination in one change set")


def _locator_projection(locator: Locator) -> dict[str, object]:
    if isinstance(locator, ByteSpan):
        return {"type": "byte_span", "start": locator.start, "end": locator.end}
    if isinstance(locator, SectionLabel):
        return {"type": "section", "label": locator.label}
    raise ValueError("unknown locator")


def _blob_projection(blob: BlobRef) -> dict[str, object]:
    return {"key": str(blob.key), "hash": blob.content_hash.value, "size": blob.size}


def _operation_projection(operation: Operation) -> dict[str, object]:
    if isinstance(operation, Create):
        return {
            "kind": "create",
            "artifact": operation.artifact,
            "target": operation.target.value,
            "blob": _blob_projection(operation.blob),
            "note_id": str(operation.note_id) if operation.note_id is not None else None,
        }
    if isinstance(operation, Replace):
        migration = (
            {"old": str(operation.id_migration.old_note_id), "new": str(operation.id_migration.new_note_id)}
            if operation.id_migration is not None
            else None
        )
        return {
            "kind": "replace",
            "artifact": operation.artifact,
            "target": operation.target.value,
            "expected_hash": operation.expected_hash.value,
            "expected_note_id": str(operation.expected_note_id) if operation.expected_note_id is not None else None,
            "blob": _blob_projection(operation.blob),
            "id_migration": migration,
        }
    if isinstance(operation, Move):
        return {
            "kind": "move",
            "artifact": operation.artifact,
            "source": operation.source.value,
            "source_hash": operation.source_hash.value,
            "source_note_id": str(operation.source_note_id) if operation.source_note_id is not None else None,
            "target": operation.target.value,
        }
    if isinstance(operation, Archive):
        return {
            "kind": "archive",
            "artifact": operation.artifact,
            "source": operation.source.value,
            "source_hash": operation.source_hash.value,
            "source_note_id": str(operation.source_note_id) if operation.source_note_id is not None else None,
            "target": operation.target.value,
        }
    if isinstance(operation, PublishMetadata):
        return {
            "kind": "publish_metadata",
            "artifact": "metadata",
            "target": operation.target.value,
            "expected_hash": operation.expected_hash.value if operation.expected_hash is not None else None,
            "blob": _blob_projection(operation.blob),
        }
    raise ValueError("unknown operation")


def _mapping_projection(mapping: EvidenceMapping) -> dict[str, object]:
    return {
        "source_id": str(mapping.evidence.source_id),
        "source_hash": mapping.evidence.source_hash.value,
        "evidence_locator": _locator_projection(mapping.evidence.locator),
        "output_path": mapping.output_path.value if mapping.output_path is not None else None,
        "output_locator": _locator_projection(mapping.output_locator) if mapping.output_locator is not None else None,
        "disposition": mapping.disposition,
        "omission_reason": mapping.omission_reason,
    }


def _mapping_sort_key(mapping: EvidenceMapping) -> tuple[str, str, str, str]:
    return (
        str(mapping.evidence.source_id),
        _canonical_json(_locator_projection(mapping.evidence.locator)),
        mapping.output_path.value if mapping.output_path is not None else "",
        mapping.disposition,
    )


def _issue_sort_key(issue: Issue) -> tuple[str, str, str]:
    return (issue.code, issue.severity, issue.subject_ref or "")


def _changeset_projection(change: ChangeSet) -> dict[str, object]:
    operations = [_operation_projection(operation) for operation in change.operations]
    operation_digests = [operation_digest(operation).value for operation in change.operations]
    mappings = sorted(change.evidence_mappings, key=_mapping_sort_key)
    issues = sorted(change.issues, key=_issue_sort_key)
    return {
        "schema_version": change.schema_version,
        "proposal_id": str(change.proposal_id),
        "revision_number": change.revision_number,
        "base_revision": change.base_revision,
        "git_head": change.git_head,
        "policy_digest": change.policy_digest.value,
        "operations": operation_digests,
        "operation_records": operations,
        "evidence_mappings": [_mapping_projection(mapping) for mapping in mappings],
        "issues": [
            {"code": issue.code, "severity": issue.severity, "subject_ref": issue.subject_ref} for issue in issues
        ],
    }


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _digest(prefix: bytes, value: object) -> ContentHash:
    return ContentHash(hashlib.sha256(prefix + _canonical_json(value).encode("ascii")).hexdigest())


def operation_digest(operation: Operation) -> ContentHash:
    return _digest(b"knot-base:operation:v1\x00", _operation_projection(operation))


def changeset_digest(change: ChangeSet) -> ContentHash:
    return _digest(b"knot-base:changeset:v1\x00", _changeset_projection(change))


def revision_digest(entries: Iterable[tuple[VaultRelativePath, ContentHash]], scope: str) -> Revision:
    ordered = sorted(((str(path), digest.value) for path, digest in entries), key=lambda item: item[0])
    payload = {"scope": scope, "entries": ordered}
    return Revision(hashlib.sha256(b"knot-base:revision:v1\x00" + _canonical_json(payload).encode("ascii")).hexdigest())


def permission_scope(change: ChangeSet) -> tuple[ArtifactKind, ...]:
    kinds: set[ArtifactKind] = {operation.artifact for operation in change.operations}
    order: dict[ArtifactKind, int] = {"note": 0, "attachment": 1, "original": 2, "metadata": 3}
    return tuple(sorted(kinds, key=lambda kind: order[kind]))


@dataclass(frozen=True, slots=True)
class CheckoutBinding:
    fingerprint: VaultFingerprint
    device: int
    inode: int


@dataclass(frozen=True, slots=True)
class ReviewRequest:
    version: ProposalVersion
    change_digest: ContentHash
    permission_scope: tuple[ArtifactKind, ...]
    checkout: CheckoutBinding
    rendered_preview: str


@dataclass(frozen=True, slots=True)
class ReviewDecision:
    approved: bool
    version: ProposalVersion
    change_digest: ContentHash
    permission_scope: tuple[ArtifactKind, ...]
    checkout: CheckoutBinding
    session_challenge: str
    reviewer: str

    def __post_init__(self) -> None:
        if not self.session_challenge:
            raise ValueError("session challenge is required")
        if not self.reviewer:
            raise ValueError("reviewer is required")
        if not self.permission_scope:
            raise ValueError("permission scope is required")


@dataclass(frozen=True, slots=True)
class ApplyRequest:
    version: ProposalVersion
    change_digest: ContentHash
    permission_scope: tuple[ArtifactKind, ...]
    checkout: CheckoutBinding
    session_challenge: str


_PERMIT_SEAL = object()
Claim = Callable[[], Result[None]]


@dataclass(frozen=True, slots=True)
class ApplyPermit:
    request: ApplyRequest
    _claim: Claim = field(repr=False, compare=False)
    _seal: object = field(repr=False, compare=False, default=None)

    def __post_init__(self) -> None:
        if self._seal is not _PERMIT_SEAL:
            raise ValueError("permit must be issued by a trusted verifier in this process")

    @classmethod
    def _issue(cls, request: ApplyRequest, claim: Claim) -> ApplyPermit:
        return cls(request=request, _claim=claim, _seal=_PERMIT_SEAL)

    def claim(self) -> Result[None]:
        return self._claim()


@dataclass(frozen=True, slots=True)
class ApplyReceipt:
    change_digest: ContentHash
    status: Literal["applied", "already_applied"]
    resulting_revision: Revision


@dataclass(frozen=True, slots=True)
class TrustedSession:
    checkout: CheckoutBinding
    session_challenge: str

    def __post_init__(self) -> None:
        if not self.session_challenge:
            raise ValueError("session challenge is required")
