"""Note identity classification and inert UUIDv4 migration drafts.

Drafts are proposals. This module never builds a ChangeSet, never applies anything and
has no writer capability.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from typing import Protocol

from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.markdown import Frontmatter
from knot_base.domain.structure import SourceSpan
from knot_base.domain.vault import VaultInventory, inventory_digest

IDENTITY_REPORT_SCHEMA_VERSION = 1
IDENTITY_DRAFT_SCHEMA_VERSION = 1


class UuidFactory(Protocol):
    def new(self) -> uuid.UUID: ...


@dataclass(frozen=True, slots=True)
class IdentityFinding:
    path: VaultRelativePath
    status: str
    raw_id: str | None
    note_id: NoteId | None
    duplicate_group: str | None
    id_span: SourceSpan | None
    keep_existing: bool = False
    frontmatter_span: SourceSpan | None = None
    insertion_offset: int | None = None
    base_note_hash: ContentHash | None = None

    def __post_init__(self) -> None:
        if self.status not in {
            "valid",
            "missing",
            "duplicate",
            "invalid_format",
            "malformed_frontmatter",
            "unexamined",
        }:
            raise ValueError("unknown identity status")
        if self.status == "valid" and self.note_id is None:
            raise ValueError("valid identities require a note id")
        if self.status != "valid" and self.note_id is not None:
            raise ValueError("only valid identities carry a note id")


@dataclass(frozen=True, slots=True)
class IdentityReport:
    schema_version: int
    findings: tuple[IdentityFinding, ...]
    complete: bool

    def __post_init__(self) -> None:
        if self.schema_version != IDENTITY_REPORT_SCHEMA_VERSION:
            raise ValueError("unsupported identity report schema version")
        if list(self.findings) != sorted(self.findings, key=lambda item: item.path.value):
            raise ValueError("identity findings must be sorted by path")


def _valid_note_id(raw: str) -> NoteId | None:
    try:
        return NoteId.parse(raw)
    except ValueError:
        return None


def classify_identities(
    inventory: VaultInventory,
    frontmatter_by_path: tuple[tuple[VaultRelativePath, Frontmatter | None], ...],
) -> IdentityReport:
    frontmatter = {path.value: value for path, value in frontmatter_by_path}
    provisional: list[IdentityFinding] = []
    for entry in inventory.entries:
        if entry.kind != "note":
            continue
        parsed = frontmatter.get(entry.path.value)
        base_hash = entry.content_hash
        if parsed is None:
            provisional.append(
                IdentityFinding(
                    entry.path,
                    "unexamined",
                    None,
                    None,
                    None,
                    None,
                    False,
                    None,
                    None,
                    base_hash,
                )
            )
            continue
        if parsed.status in {"unparseable", "too_large"}:
            provisional.append(
                IdentityFinding(
                    entry.path,
                    "malformed_frontmatter",
                    None,
                    None,
                    None,
                    None,
                    False,
                    parsed.span,
                    parsed.insertion_offset,
                    base_hash,
                )
            )
            continue
        id_entry = next((item for item in parsed.entries if item.key == "id"), None)
        if parsed.status == "absent" or id_entry is None:
            offset = parsed.insertion_offset if parsed.status != "absent" else 0
            provisional.append(
                IdentityFinding(
                    entry.path,
                    "missing",
                    None,
                    None,
                    None,
                    None,
                    False,
                    parsed.span,
                    offset,
                    base_hash,
                )
            )
            continue
        if id_entry.kind != "scalar" or parsed.id_value is None:
            provisional.append(
                IdentityFinding(
                    entry.path,
                    "malformed_frontmatter",
                    None,
                    None,
                    None,
                    id_entry.value_span,
                    False,
                    parsed.span,
                    parsed.insertion_offset,
                    base_hash,
                )
            )
            continue
        note_id = _valid_note_id(parsed.id_value)
        if note_id is None:
            provisional.append(
                IdentityFinding(
                    entry.path,
                    "invalid_format",
                    parsed.id_value,
                    None,
                    None,
                    id_entry.value_span,
                    False,
                    parsed.span,
                    parsed.insertion_offset,
                    base_hash,
                )
            )
            continue
        provisional.append(
            IdentityFinding(
                entry.path,
                "valid",
                parsed.id_value,
                note_id,
                None,
                id_entry.value_span,
                False,
                parsed.span,
                parsed.insertion_offset,
                base_hash,
            )
        )

    groups: dict[str, list[IdentityFinding]] = {}
    for finding in provisional:
        if finding.status == "valid" and finding.raw_id is not None:
            groups.setdefault(finding.raw_id, []).append(finding)

    findings: list[IdentityFinding] = []
    for finding in provisional:
        if finding.status != "valid" or finding.raw_id is None:
            findings.append(finding)
            continue
        members = groups.get(finding.raw_id, [])
        if len(members) <= 1:
            findings.append(finding)
            continue
        keeper = min(members, key=lambda item: item.path.value)
        findings.append(
            IdentityFinding(
                finding.path,
                "duplicate",
                finding.raw_id,
                None,
                finding.raw_id,
                finding.id_span,
                finding.path.value == keeper.path.value,
                finding.frontmatter_span,
                finding.insertion_offset,
                finding.base_note_hash,
            )
        )
    findings.sort(key=lambda item: item.path.value)
    return IdentityReport(
        IDENTITY_REPORT_SCHEMA_VERSION,
        tuple(findings),
        inventory.complete and all(item.status != "unexamined" for item in findings),
    )


@dataclass(frozen=True, slots=True)
class UuidMigrationDraft:
    draft_id: str
    path: VaultRelativePath
    operation: str
    current_id_raw: str | None
    proposed_note_id: NoteId
    id_span: SourceSpan | None
    frontmatter_span: SourceSpan | None
    insertion_offset: int
    base_note_hash: ContentHash
    base_inventory_digest: str
    base_git_head: str | None

    def __post_init__(self) -> None:
        if self.operation not in {"add_id", "replace_id"}:
            raise ValueError("unknown draft operation")
        if self.insertion_offset < 0:
            raise ValueError("insertion offset must be nonnegative")
        expected = _draft_id(self.path, self.operation, self.current_id_raw, self.base_inventory_digest)
        if self.draft_id != expected:
            raise ValueError("draft id does not match its stable inputs")


def _draft_id(path: VaultRelativePath, operation: str, current_id_raw: str | None, digest: str) -> str:
    payload = "\x1f".join((path.value, operation, current_id_raw or "", digest))
    return hashlib.sha256(b"knot-base:uuid-draft:v1\x00" + payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class IdentityDraftSet:
    schema_version: int
    inventory_digest: str
    base_git_head: str | None
    findings: tuple[IdentityFinding, ...]
    drafts: tuple[UuidMigrationDraft, ...]
    no_apply: bool = True

    def __post_init__(self) -> None:
        if self.schema_version != IDENTITY_DRAFT_SCHEMA_VERSION:
            raise ValueError("unsupported identity draft schema version")
        if self.no_apply is not True:
            raise ValueError("identity drafts are never applicable in v1-02")
        if len(self.inventory_digest) != 64:
            raise ValueError("inventory digest must be 64 characters")
        if list(self.drafts) != sorted(self.drafts, key=lambda item: (item.path.value, item.draft_id)):
            raise ValueError("drafts must be sorted")
        if len({draft.draft_id for draft in self.drafts}) != len(self.drafts):
            raise ValueError("draft ids must be unique")


def plan_identity_drafts(
    report: IdentityReport,
    inventory: VaultInventory,
    base_git_head: str | None,
    id_factory: UuidFactory,
) -> IdentityDraftSet:
    digest = inventory_digest(inventory).value
    existing = {finding.raw_id for finding in report.findings if finding.raw_id is not None}
    proposed: set[str] = set()
    drafts: list[UuidMigrationDraft] = []
    for finding in report.findings:
        if finding.status not in {"missing", "invalid_format", "duplicate"}:
            continue
        if finding.status == "duplicate" and finding.keep_existing:
            continue
        note_id = _fresh_note_id(id_factory, existing | proposed)
        proposed.add(note_id.value)
        operation = "add_id" if finding.status == "missing" else "replace_id"
        base_hash = finding.base_note_hash or ContentHash("0" * 64)
        insertion = finding.insertion_offset if finding.insertion_offset is not None else 0
        drafts.append(
            UuidMigrationDraft(
                draft_id=_draft_id(finding.path, operation, finding.raw_id, digest),
                path=finding.path,
                operation=operation,
                current_id_raw=finding.raw_id,
                proposed_note_id=note_id,
                id_span=finding.id_span,
                frontmatter_span=finding.frontmatter_span,
                insertion_offset=insertion,
                base_note_hash=base_hash,
                base_inventory_digest=digest,
                base_git_head=base_git_head,
            )
        )
    drafts.sort(key=lambda item: (item.path.value, item.draft_id))
    return IdentityDraftSet(
        IDENTITY_DRAFT_SCHEMA_VERSION,
        digest,
        base_git_head,
        report.findings,
        tuple(drafts),
        no_apply=True,
    )


def _fresh_note_id(factory: UuidFactory, taken: set[str]) -> NoteId:
    for _attempt in range(128):
        candidate = factory.new()
        if candidate.version != 4 or candidate.variant != uuid.RFC_4122:
            continue
        value = str(candidate)
        if value not in taken:
            return NoteId(value)
    raise ValueError("uuid factory did not produce a fresh UUIDv4")


def draft_set_to_payload(draft_set: IdentityDraftSet) -> dict[str, object]:
    return {
        "schema_version": draft_set.schema_version,
        "inventory_digest": draft_set.inventory_digest,
        "base_git_head": draft_set.base_git_head,
        "no_apply": True,
        "findings": [
            {
                "path": finding.path.value,
                "status": finding.status,
                "raw_id": finding.raw_id,
                "note_id": finding.note_id.value if finding.note_id is not None else None,
                "duplicate_group": finding.duplicate_group,
                "keep_existing": finding.keep_existing,
            }
            for finding in draft_set.findings
        ],
        "drafts": [
            {
                "draft_id": draft.draft_id,
                "path": draft.path.value,
                "operation": draft.operation,
                "current_id_raw": draft.current_id_raw,
                "proposed_note_id": draft.proposed_note_id.value,
                "insertion_offset": draft.insertion_offset,
                "base_note_hash": draft.base_note_hash.value,
                "base_inventory_digest": draft.base_inventory_digest,
                "base_git_head": draft.base_git_head,
            }
            for draft in draft_set.drafts
        ],
    }
