"""Versioned, inert review ChangeSets for v1-06.

A reviewed change is data: typed operations, exact before/after effects, attachment and
evidence bindings. It never carries executable instructions and it never authorizes a
write by itself. The trusted applier is the only consumer that may turn an approved
revision into filesystem effects.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from typing import Literal, cast

from knot_base.domain.changes import (
    MAX_MANIFEST_BYTES,
    MAX_MAPPINGS,
    MAX_OPERATIONS,
    CheckoutBinding,
    EvidenceMapping,
    IdMigration,
)
from knot_base.domain.identity import (
    ContentHash,
    NoteId,
    ProposalId,
    Revision,
    VaultFingerprint,
    VaultRelativePath,
)
from knot_base.domain.records import BlobRef, ByteSpan, Locator
from knot_base.domain.results import Issue

REVIEW_SCHEMA_VERSION = 2
MAX_TRANSACTION_BYTES = 256 * 1024 * 1024
MAX_REVIEW_ACKNOWLEDGEMENTS = 64
MAX_LINK_SPANS = 4096
MAX_RISK_TEXT = 240

ReviewOpKind = Literal["CREATE", "EDIT", "MOVE", "ARCHIVE", "DELETE", "RELINK", "ATTACH", "PUBLISH_METADATA"]
ReviewArtifact = Literal["note", "attachment", "original", "metadata"]
ReviewOriginKind = Literal["compiler", "identity", "operator"]

_REVIEW_KINDS = frozenset({"CREATE", "EDIT", "MOVE", "ARCHIVE", "DELETE", "RELINK", "ATTACH", "PUBLISH_METADATA"})
_ARTIFACTS = frozenset({"note", "attachment", "original", "metadata"})
_ORIGINS = frozenset({"compiler", "identity", "operator"})
_METADATA_ROOT = ".knowledge/"


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _digest(prefix: bytes, value: object) -> ContentHash:
    return ContentHash(hashlib.sha256(prefix + _canonical_json(value).encode("ascii")).hexdigest())


def _has_control_characters(value: str) -> bool:
    return any(unicodedata.category(character).startswith("C") for character in value)


def _validate_content_path(path: VaultRelativePath) -> None:
    if _has_control_characters(path.value):
        raise ValueError("reviewed paths must not contain control characters")
    if path.value.startswith(_METADATA_ROOT):
        return
    if any(part.startswith(".") for part in path.parts):
        raise ValueError("hidden namespaces require the .knowledge/ allowlist")


@dataclass(frozen=True, slots=True)
class FileEffect:
    path: VaultRelativePath
    artifact: ReviewArtifact
    note_id: NoteId | None
    content_hash: ContentHash
    size: int | None = None
    raw_id: str | None = None

    def __post_init__(self) -> None:
        _validate_content_path(self.path)
        if self.artifact not in _ARTIFACTS:
            raise ValueError("unknown reviewed artifact")
        if self.artifact == "note" and self.note_id is None and self.raw_id is None:
            raise ValueError("note effects require a canonical UUID or an authorized raw identity")
        if self.artifact != "note" and (self.note_id is not None or self.raw_id is not None):
            raise ValueError("non-note effects cannot carry a note identity")
        if self.size is not None and self.size < 0:
            raise ValueError("effect size must be nonnegative")


def _effect_payload(effect: FileEffect | None) -> dict[str, object] | None:
    if effect is None:
        return None
    return {
        "path": effect.path.value,
        "artifact": effect.artifact,
        "note_id": str(effect.note_id) if effect.note_id is not None else None,
        "raw_id": effect.raw_id,
        "hash": effect.content_hash.value,
        "size": effect.size,
    }


def _effect_from_payload(value: object) -> FileEffect | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"path", "artifact", "note_id", "raw_id", "hash", "size"}:
        raise ValueError("malformed file effect")
    size = value["size"]
    if size is not None and type(size) is not int:
        raise ValueError("malformed file effect size")
    raw_id = value["raw_id"]
    if raw_id is not None and not isinstance(raw_id, str):
        raise ValueError("malformed raw identity")
    return FileEffect(
        path=VaultRelativePath(str(value["path"])),
        artifact=cast(ReviewArtifact, str(value["artifact"])),
        note_id=NoteId(str(value["note_id"])) if value["note_id"] is not None else None,
        content_hash=ContentHash(str(value["hash"])),
        size=size,
        raw_id=raw_id,
    )


def _blob_payload(blob: BlobRef | None) -> dict[str, object] | None:
    if blob is None:
        return None
    return {"key": str(blob.key), "hash": blob.content_hash.value, "size": blob.size}


def _blob_from_payload(value: object) -> BlobRef | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"key", "hash", "size"}:
        raise ValueError("malformed review blob")
    return BlobRef(str(value["key"]), ContentHash(str(value["hash"])), int(value["size"]))  # type: ignore[arg-type]


def _migration_payload(migration: IdMigration | None) -> dict[str, str] | None:
    if migration is None:
        return None
    return {"old": str(migration.old_note_id), "new": str(migration.new_note_id)}


def _migration_from_payload(value: object) -> IdMigration | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"old", "new"}:
        raise ValueError("malformed id migration")
    return IdMigration(NoteId(str(value["old"])), NoteId(str(value["new"])))


def _op_projection(operation: ReviewedOperation) -> dict[str, object]:
    return {
        "ordinal": operation.ordinal,
        "kind": operation.kind,
        "artifact": operation.artifact,
        "target": operation.target.value,
        "before": _effect_payload(operation.before),
        "after": _effect_payload(operation.after),
        "blob": _blob_payload(operation.blob),
        "note_id": str(operation.note_id) if operation.note_id is not None else None,
        "source_path": operation.source_path.value if operation.source_path is not None else None,
        "id_migration": _migration_payload(operation.id_migration),
        "link_spans": [[span.start, span.end] for span in operation.link_spans],
        "destructive": operation.destructive,
    }


@dataclass(frozen=True, slots=True)
class ReviewedOperation:
    ordinal: int
    kind: ReviewOpKind
    artifact: ReviewArtifact
    target: VaultRelativePath
    before: FileEffect | None
    after: FileEffect | None
    blob: BlobRef | None = None
    note_id: NoteId | None = None
    source_path: VaultRelativePath | None = None
    id_migration: IdMigration | None = None
    link_spans: tuple[ByteSpan, ...] = ()
    destructive: bool = False
    op_id: ContentHash | None = None

    def __post_init__(self) -> None:
        if self.ordinal < 0:
            raise ValueError("operation ordinal must be nonnegative")
        if self.kind not in _REVIEW_KINDS:
            raise ValueError("unknown reviewed operation kind")
        if self.artifact not in _ARTIFACTS:
            raise ValueError("unknown reviewed artifact")
        _validate_content_path(self.target)
        if len(self.link_spans) > MAX_LINK_SPANS:
            raise ValueError("too many reviewed link spans")
        if self.kind in {"CREATE", "ATTACH"}:
            if self.before is not None or self.after is None or self.blob is None:
                raise ValueError("create operations require only a postimage blob")
        elif self.kind == "EDIT":
            if self.before is None or self.after is None or self.blob is None:
                raise ValueError("edit operations require a preimage and postimage")
            if self.before.path != self.after.path:
                raise ValueError("edits preserve the path")
            if self.before.note_id != self.after.note_id and self.id_migration is None and self.before.raw_id is None:
                raise ValueError("only an explicit migration may change a note UUID on edit")
        elif self.kind == "RELINK":
            if self.before is None or self.after is None or self.blob is None or not self.link_spans:
                raise ValueError("relinks require link spans and both effects")
            if self.before.path != self.after.path:
                raise ValueError("relinks preserve the path")
        elif self.kind in {"MOVE", "ARCHIVE"}:
            if self.before is None or self.after is None or self.blob is not None:
                raise ValueError("relocations carry byte-identical effects only")
            if self.before.content_hash != self.after.content_hash:
                raise ValueError("relocations are byte identical")
            if self.before.note_id != self.after.note_id:
                raise ValueError("relocations preserve the note UUID")
        elif self.kind == "DELETE":
            if self.before is None or self.after is not None or self.blob is not None or not self.destructive:
                raise ValueError("deletes require an acknowledged preimage only")
        elif self.kind == "PUBLISH_METADATA":
            if self.after is None or self.blob is None:
                raise ValueError("metadata publication requires a postimage blob")
            if self.artifact != "metadata" or not self.after.path.value.startswith(_METADATA_ROOT):
                raise ValueError("metadata publication is restricted to .knowledge/")
        if self.artifact == "note" and self.kind != "DELETE" and self.note_id is None:
            raise ValueError("note operations require a canonical UUID")

    def canonical_projection(self) -> dict[str, object]:
        return _op_projection(self)

    def compute_id(self, origin_ref: str) -> ContentHash:
        payload = {
            "origin": origin_ref,
            "record": _op_projection(self),
        }
        return _digest(b"knot-base:reviewed-operation:v2\x00", payload)


def operation_id(origin_ref: str, operation: ReviewedOperation) -> ContentHash:
    return operation.compute_id(origin_ref)


@dataclass(frozen=True, slots=True)
class ReviewedChangeSet:
    schema_version: int
    proposal_id: ProposalId
    revision_number: int
    base_revision: Revision
    git_head: str
    policy_digest: ContentHash
    checkout: CheckoutBinding
    origin_kind: ReviewOriginKind
    origin_ref: str
    origin_digest: ContentHash
    retrieval_generation: str
    inventory_digest: ContentHash
    review_manifest_hash: ContentHash | None
    operations: tuple[ReviewedOperation, ...]
    evidence_mappings: tuple[EvidenceMapping, ...] = ()
    assets: tuple[FileEffect, ...] = ()
    issues: tuple[Issue, ...] = ()
    risks: tuple[str, ...] = ()
    acknowledgements: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.schema_version != REVIEW_SCHEMA_VERSION:
            raise ValueError("unsupported review schema version")
        if not self.proposal_id:
            raise ValueError("proposal id is required")
        if self.revision_number < 1:
            raise ValueError("revision number must be positive")
        if not self.base_revision:
            raise ValueError("base revision is required")
        if len(self.git_head) not in {40, 64} or any(char not in "0123456789abcdef" for char in self.git_head):
            raise ValueError("git head must be a lowercase hex object id")
        if self.origin_kind not in _ORIGINS:
            raise ValueError("unknown review origin")
        if not self.origin_ref.strip() or not self.retrieval_generation.strip():
            raise ValueError("review origin and retrieval generation are required")
        if not self.operations:
            raise ValueError("a reviewed change requires at least one operation")
        if len(self.operations) > MAX_OPERATIONS:
            raise ValueError("too many reviewed operations")
        if len(self.evidence_mappings) > MAX_MAPPINGS:
            raise ValueError("too many evidence mappings")
        if len(self.acknowledgements) > MAX_REVIEW_ACKNOWLEDGEMENTS:
            raise ValueError("too many acknowledgements")
        if len(self.assets) > 64:
            raise ValueError("too many reviewed assets")
        if [asset.path.value for asset in self.assets] != sorted({asset.path.value for asset in self.assets}):
            raise ValueError("reviewed assets must be sorted and unique")
        if self.risks != tuple(sorted(set(self.risks))) or self.acknowledgements != tuple(
            sorted(set(self.acknowledgements))
        ):
            raise ValueError("risks and acknowledgements must be sorted and unique")
        if any(len(item) > MAX_RISK_TEXT for item in (*self.risks, *self.acknowledgements)):
            raise ValueError("review risk text is too long")
        self._validate_effects()
        self._validate_budget()
        encoded = _canonical_json(review_payload(self))
        if len(encoded.encode("ascii")) > MAX_MANIFEST_BYTES:
            raise ValueError("reviewed change manifest is too large")

    def _validate_effects(self) -> None:
        occurrences: dict[str, int] = {}
        for index, operation in enumerate(self.operations):
            if operation.ordinal != index:
                raise ValueError("reviewed operation ordinals must be contiguous")
            expected_id = operation.compute_id(self.origin_ref)
            if operation.op_id is not None and operation.op_id != expected_id:
                raise ValueError("reviewed operation id does not match its stable inputs")
            object.__setattr__(self.operations[index], "op_id", expected_id)
        paths: list[str] = []
        for operation in self.operations:
            for effect in (operation.before, operation.after):
                if effect is None:
                    continue
                key = effect.path.value.casefold()
                if key in occurrences and not (
                    occurrences[key] == operation.ordinal and operation.kind in {"EDIT", "RELINK"}
                ):
                    raise ValueError("reviewed paths overlap across operations")
                occurrences[key] = operation.ordinal
                paths.append(effect.path.value)
        for left in paths:
            for right in paths:
                if left == right:
                    continue
                if left.startswith(f"{right}/") or right.startswith(f"{left}/"):
                    raise ValueError("reviewed paths collide with a directory prefix")
        for operation in self.operations:
            if operation.kind == "DELETE" and operation.after is not None:
                raise ValueError("deletes have no postimage")
            if operation.destructive and operation.kind != "DELETE":
                raise ValueError("only deletes are destructive")
        if any(_has_control_characters(path) for path in paths):
            raise ValueError("reviewed paths must not contain control characters")

    def _validate_budget(self) -> None:
        total = 0
        for operation in self.operations:
            if operation.blob is not None:
                total += max(operation.blob.size, 0)
            if operation.before is not None and operation.before.size is not None:
                total += operation.before.size
            if operation.after is not None and operation.after.size is not None:
                total += operation.after.size
        if total > MAX_TRANSACTION_BYTES:
            raise ValueError("reviewed transaction exceeds the byte budget")


def _locator_projection(locator: object) -> dict[str, object]:
    from knot_base.domain.records import SectionLabel

    if isinstance(locator, ByteSpan):
        return {"type": "byte_span", "start": locator.start, "end": locator.end}
    if isinstance(locator, SectionLabel):
        return {"type": "section", "label": locator.label}
    raise ValueError("unknown locator")


def _locator_from_payload(value: object) -> Locator:
    from knot_base.domain.records import SectionLabel

    if not isinstance(value, dict):
        raise ValueError("malformed locator")
    if value.get("type") == "byte_span" and set(value) == {"type", "start", "end"}:
        return ByteSpan(int(value["start"]), int(value["end"]))
    if value.get("type") == "section" and set(value) == {"type", "label"}:
        return SectionLabel(str(value["label"]))
    raise ValueError("malformed locator")


def _evidence_payload(mapping: EvidenceMapping) -> dict[str, object]:
    return {
        "source_id": str(mapping.evidence.source_id),
        "source_hash": mapping.evidence.source_hash.value,
        "locator": _locator_projection(mapping.evidence.locator),
        "output_path": mapping.output_path.value if mapping.output_path is not None else None,
        "output_locator": _locator_projection(mapping.output_locator) if mapping.output_locator is not None else None,
        "disposition": mapping.disposition,
        "reason": mapping.omission_reason,
    }


def review_payload(change: ReviewedChangeSet) -> dict[str, object]:
    return {
        "schema_version": change.schema_version,
        "proposal_id": str(change.proposal_id),
        "revision_number": change.revision_number,
        "base_revision": change.base_revision,
        "git_head": change.git_head,
        "policy_digest": change.policy_digest.value,
        "checkout": {
            "fingerprint": change.checkout.fingerprint.value,
            "device": change.checkout.device,
            "inode": change.checkout.inode,
        },
        "origin": {"kind": change.origin_kind, "ref": change.origin_ref, "digest": change.origin_digest.value},
        "retrieval_generation": change.retrieval_generation,
        "inventory_digest": change.inventory_digest.value,
        "review_manifest_hash": (
            change.review_manifest_hash.value if change.review_manifest_hash is not None else None
        ),
        "operations": [_op_projection(operation) for operation in change.operations],
        "assets": [_effect_payload(asset) for asset in change.assets],
        "evidence_mappings": [_evidence_payload(mapping) for mapping in change.evidence_mappings],
        "issues": [
            {"code": issue.code, "severity": issue.severity, "subject_ref": issue.subject_ref}
            for issue in change.issues
        ],
        "risks": list(change.risks),
        "acknowledgements": list(change.acknowledgements),
    }


def review_digest(change: ReviewedChangeSet) -> ContentHash:
    return _digest(b"knot-base:reviewed-changeset:v2\x00", review_payload(change))


def review_scope(change: ReviewedChangeSet) -> tuple[str, ...]:
    paths: set[str] = set()
    for operation in change.operations:
        for effect in (operation.before, operation.after):
            if effect is not None:
                paths.add(effect.path.value)
        paths.add(operation.target.value)
    return tuple(sorted(paths))


def required_acknowledgements(change: ReviewedChangeSet) -> tuple[str, ...]:
    required: set[str] = set()
    for operation in change.operations:
        if operation.kind == "DELETE":
            required.add(f"delete:{operation.op_id.value if operation.op_id else operation.ordinal}")
    for issue in change.issues:
        if issue.severity == "blocking":
            required.add(f"issue:{issue.code}")
    return tuple(sorted(required))


def make_operation(origin_ref: str, **fields: object) -> ReviewedOperation:
    operation = ReviewedOperation(**fields)  # type: ignore[arg-type]
    return ReviewedOperation(
        ordinal=operation.ordinal,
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
        op_id=operation.compute_id(origin_ref),
    )


def change_to_payload(change: ReviewedChangeSet) -> dict[str, object]:
    return review_payload(change)


def encode_review_changeset(change: ReviewedChangeSet) -> bytes:
    return _canonical_json(review_payload(change)).encode("ascii")


def decode_review_changeset(raw: bytes) -> ReviewedChangeSet:
    if not isinstance(raw, bytes) or len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError("reviewed change is too large")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("malformed reviewed change") from exc
    if not isinstance(payload, dict):
        raise ValueError("malformed reviewed change")
    required = {
        "schema_version",
        "proposal_id",
        "revision_number",
        "base_revision",
        "git_head",
        "policy_digest",
        "checkout",
        "origin",
        "retrieval_generation",
        "inventory_digest",
        "review_manifest_hash",
        "operations",
        "assets",
        "evidence_mappings",
        "issues",
        "risks",
        "acknowledgements",
    }
    if set(payload) != required or payload["schema_version"] != REVIEW_SCHEMA_VERSION:
        raise ValueError("unsupported reviewed change")
    checkout_value = payload["checkout"]
    if not isinstance(checkout_value, dict) or set(checkout_value) != {"fingerprint", "device", "inode"}:
        raise ValueError("malformed checkout binding")
    origin_value = payload["origin"]
    if not isinstance(origin_value, dict) or set(origin_value) != {"kind", "ref", "digest"}:
        raise ValueError("malformed review origin")
    raw_operations = payload["operations"]
    if not isinstance(raw_operations, list):
        raise ValueError("malformed reviewed operations")
    operations = tuple(_operation_from_payload(item) for item in raw_operations)
    raw_assets = payload["assets"]
    if not isinstance(raw_assets, list):
        raise ValueError("malformed reviewed assets")
    assets = tuple(effect for effect in (_effect_from_payload(item) for item in raw_assets) if effect is not None)
    if len(assets) != len(raw_assets):
        raise ValueError("malformed reviewed asset")
    raw_mappings = payload["evidence_mappings"]
    if not isinstance(raw_mappings, list):
        raise ValueError("malformed evidence mappings")
    mappings = tuple(_mapping_from_payload(item) for item in raw_mappings)
    raw_issues = payload["issues"]
    if not isinstance(raw_issues, list):
        raise ValueError("malformed review issues")
    issues = tuple(
        Issue(
            code=str(item["code"]),
            severity=cast(Literal["info", "warning", "error", "blocking"], str(item["severity"])),
            subject_ref=str(item["subject_ref"]) if item["subject_ref"] is not None else None,
        )
        for item in raw_issues
        if isinstance(item, dict) and set(item) == {"code", "severity", "subject_ref"}
    )
    if len(issues) != len(raw_issues):
        raise ValueError("malformed review issue")
    raw_manifest = payload["review_manifest_hash"]
    risks = payload["risks"]
    acknowledgements = payload["acknowledgements"]
    if (
        not isinstance(risks, list)
        or not all(isinstance(item, str) for item in risks)
        or not isinstance(acknowledgements, list)
        or not all(isinstance(item, str) for item in acknowledgements)
    ):
        raise ValueError("malformed review text")
    return ReviewedChangeSet(
        schema_version=REVIEW_SCHEMA_VERSION,
        proposal_id=ProposalId(str(payload["proposal_id"])),
        revision_number=int(payload["revision_number"]),
        base_revision=Revision(str(payload["base_revision"])),
        git_head=str(payload["git_head"]),
        policy_digest=ContentHash(str(payload["policy_digest"])),
        checkout=CheckoutBinding(
            VaultFingerprint(str(checkout_value["fingerprint"])),
            int(checkout_value["device"]),
            int(checkout_value["inode"]),
        ),
        origin_kind=cast(ReviewOriginKind, str(origin_value["kind"])),
        origin_ref=str(origin_value["ref"]),
        origin_digest=ContentHash(str(origin_value["digest"])),
        retrieval_generation=str(payload["retrieval_generation"]),
        inventory_digest=ContentHash(str(payload["inventory_digest"])),
        review_manifest_hash=ContentHash(str(raw_manifest)) if raw_manifest is not None else None,
        operations=operations,
        evidence_mappings=mappings,
        assets=assets,
        issues=issues,
        risks=tuple(str(item) for item in risks),
        acknowledgements=tuple(str(item) for item in acknowledgements),
    )


def _operation_from_payload(value: object) -> ReviewedOperation:
    if not isinstance(value, dict):
        raise ValueError("malformed reviewed operation")
    required = {
        "ordinal",
        "kind",
        "artifact",
        "target",
        "before",
        "after",
        "blob",
        "note_id",
        "source_path",
        "id_migration",
        "link_spans",
        "destructive",
    }
    if set(value) != required:
        raise ValueError("malformed reviewed operation")
    raw_spans = value["link_spans"]
    if not isinstance(raw_spans, list):
        raise ValueError("malformed link spans")
    spans = tuple(
        ByteSpan(int(item[0]), int(item[1]))
        for item in raw_spans
        if isinstance(item, list) and len(item) == 2 and all(type(part) is int for part in item)
    )
    if len(spans) != len(raw_spans):
        raise ValueError("malformed link span")
    return ReviewedOperation(
        ordinal=int(value["ordinal"]),
        kind=cast(ReviewOpKind, str(value["kind"])),
        artifact=cast(ReviewArtifact, str(value["artifact"])),
        target=VaultRelativePath(str(value["target"])),
        before=_effect_from_payload(value["before"]),
        after=_effect_from_payload(value["after"]),
        blob=_blob_from_payload(value["blob"]),
        note_id=NoteId(str(value["note_id"])) if value["note_id"] is not None else None,
        source_path=VaultRelativePath(str(value["source_path"])) if value["source_path"] is not None else None,
        id_migration=_migration_from_payload(value["id_migration"]),
        link_spans=spans,
        destructive=bool(value["destructive"]),
    )


def _mapping_from_payload(value: object) -> EvidenceMapping:
    if not isinstance(value, dict):
        raise ValueError("malformed evidence mapping")
    required = {"source_id", "source_hash", "locator", "output_path", "output_locator", "disposition", "reason"}
    if set(value) != required:
        raise ValueError("malformed evidence mapping")
    from knot_base.domain.records import EvidenceRef

    output_path = value["output_path"]
    return EvidenceMapping(
        evidence=EvidenceRef(
            source_id=str(value["source_id"]),  # type: ignore[arg-type]
            source_hash=ContentHash(str(value["source_hash"])),
            locator=_locator_from_payload(value["locator"]),
        ),
        output_path=VaultRelativePath(str(output_path)) if output_path is not None else None,
        output_locator=(
            _locator_from_payload(value["output_locator"]) if value["output_locator"] is not None else None
        ),
        disposition=cast(Literal["preserved", "relocated", "omitted"], str(value["disposition"])),
        omission_reason=str(value["reason"]) if value["reason"] is not None else None,
    )


__all__ = [
    "MAX_TRANSACTION_BYTES",
    "REVIEW_SCHEMA_VERSION",
    "FileEffect",
    "ReviewArtifact",
    "ReviewOpKind",
    "ReviewOriginKind",
    "ReviewedChangeSet",
    "ReviewedOperation",
    "change_to_payload",
    "decode_review_changeset",
    "encode_review_changeset",
    "make_operation",
    "operation_id",
    "required_acknowledgements",
    "review_digest",
    "review_payload",
    "review_scope",
]
