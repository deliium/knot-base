"""Strict, bounded JSON codecs for compiler drafts and coverage reports.

Only the existing domain constructors are used. Unknown versions, tags, fields, duplicate
keys, invalid UTF-8 and over-limit payloads fail closed; a draft cannot be loaded unless
its change digest, report hash and blob metadata agree.
"""

from __future__ import annotations

import json
from typing import Literal, cast

from knot_base.domain.changes import (
    Archive,
    ChangeSet,
    CheckoutBinding,
    Create,
    EvidenceMapping,
    Move,
    Operation,
    PublishMetadata,
    Replace,
    changeset_digest,
)
from knot_base.domain.compilation import (
    COVERAGE_SCHEMA_VERSION,
    SUPPORTED_DRAFT_SCHEMA_VERSIONS,
    AssetExpectation,
    CoverageCounters,
    CoverageReport,
    DraftEnvelope,
    LineageDestination,
    LineageRow,
    LinkMigration,
    NoteRole,
    ReviewDecisionRecord,
    ReviewManifest,
    ReviewOutput,
    SnapshotKey,
    canonical_json,
    coverage_report_hash,
    review_manifest_hash,
    review_manifest_payload,
)
from knot_base.domain.identity import (
    BlobKey,
    ContentHash,
    NoteId,
    ProposalId,
    Revision,
    SourceId,
    StructuralNodeId,
    VaultRelativePath,
)
from knot_base.domain.identity import VaultFingerprint as VaultFp
from knot_base.domain.records import BlobRef, ByteSpan, EvidenceRef, SectionLabel
from knot_base.domain.results import Issue
from knot_base.domain.structure import SourceSpan

MAX_ENVELOPE_BYTES = 4 * 1024 * 1024
MAX_REPORT_JSON_BYTES = 8 * 1024 * 1024


def _span_payload(span: SourceSpan) -> list[int]:
    return [span.start_byte, span.end_byte, span.start_line, span.end_line, span.start_column, span.end_column]


def _span_from_payload(value: object) -> SourceSpan:
    if not isinstance(value, list) or len(value) != 6 or any(type(item) is not int for item in value):
        raise ValueError("malformed span")
    return SourceSpan(*value)


def _blob_payload(blob: BlobRef) -> dict[str, object]:
    return {"key": str(blob.key), "hash": blob.content_hash.value, "size": blob.size}


def _blob_from_payload(value: object) -> BlobRef:
    if not isinstance(value, dict) or set(value) != {"key", "hash", "size"}:
        raise ValueError("malformed blob")
    return BlobRef(BlobKey(str(value["key"])), ContentHash(str(value["hash"])), int(value["size"]))


def _locator_payload(locator: object) -> dict[str, object]:
    if isinstance(locator, ByteSpan):
        return {"type": "byte_span", "start": locator.start, "end": locator.end}
    if isinstance(locator, SectionLabel):
        return {"type": "section", "label": locator.label}
    raise ValueError("unknown locator")


def _locator_from_payload(value: object) -> ByteSpan | SectionLabel:
    if not isinstance(value, dict):
        raise ValueError("malformed locator")
    kind = value.get("type")
    if kind == "byte_span" and set(value) == {"type", "start", "end"}:
        return ByteSpan(int(value["start"]), int(value["end"]))
    if kind == "section" and set(value) == {"type", "label"}:
        return SectionLabel(str(value["label"]))
    raise ValueError("malformed locator")


def _evidence_payload(evidence: EvidenceRef) -> dict[str, object]:
    return {
        "source_id": str(evidence.source_id),
        "source_hash": evidence.source_hash.value,
        "locator": _locator_payload(evidence.locator),
    }


def _evidence_from_payload(value: object) -> EvidenceRef:
    if not isinstance(value, dict) or set(value) != {"source_id", "source_hash", "locator"}:
        raise ValueError("malformed evidence")
    return EvidenceRef(
        SourceId(str(value["source_id"])),
        ContentHash(str(value["source_hash"])),
        _locator_from_payload(value["locator"]),
    )


def _issue_payload(issue: Issue) -> dict[str, object]:
    return {"code": issue.code, "severity": issue.severity, "subject_ref": issue.subject_ref}


def _issue_from_payload(value: object) -> Issue:
    if not isinstance(value, dict) or set(value) != {"code", "severity", "subject_ref"}:
        raise ValueError("malformed issue")
    return Issue(
        str(value["code"]),
        cast("Literal['info', 'warning', 'error', 'blocking']", value["severity"]),
        value["subject_ref"] if value["subject_ref"] is None else str(value["subject_ref"]),
    )


def _mapping_payload(mapping: EvidenceMapping) -> dict[str, object]:
    return {
        "evidence": _evidence_payload(mapping.evidence),
        "output_path": mapping.output_path.value if mapping.output_path is not None else None,
        "output_locator": _locator_payload(mapping.output_locator) if mapping.output_locator is not None else None,
        "disposition": mapping.disposition,
        "omission_reason": mapping.omission_reason,
    }


def _mapping_from_payload(value: object) -> EvidenceMapping:
    if not isinstance(value, dict):
        raise ValueError("malformed evidence mapping")
    output_path = value.get("output_path")
    output_locator = value.get("output_locator")
    return EvidenceMapping(
        evidence=_evidence_from_payload(value.get("evidence")),
        output_path=VaultRelativePath(str(output_path)) if output_path is not None else None,
        output_locator=_locator_from_payload(output_locator) if output_locator is not None else None,
        disposition=cast("Literal['preserved', 'relocated', 'omitted']", value.get("disposition")),
        omission_reason=str(value["omission_reason"]) if value.get("omission_reason") is not None else None,
    )


def operation_to_payload(operation: Operation) -> dict[str, object]:
    if isinstance(operation, Create):
        return {
            "kind": "create",
            "artifact": operation.artifact,
            "target": operation.target.value,
            "blob": _blob_payload(operation.blob),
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
            "blob": _blob_payload(operation.blob),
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
            "blob": _blob_payload(operation.blob),
        }
    raise ValueError("unknown operation")


def operation_from_payload(value: object) -> Operation:
    if not isinstance(value, dict) or "kind" not in value:
        raise ValueError("malformed operation")
    kind = value["kind"]
    if kind == "create":
        if set(value) != {"kind", "artifact", "target", "blob", "note_id"}:
            raise ValueError("malformed create")
        note_id = value["note_id"]
        return Create(
            artifact=cast("Literal['note', 'attachment', 'original', 'metadata']", value["artifact"]),
            target=VaultRelativePath(str(value["target"])),
            blob=_blob_from_payload(value["blob"]),
            note_id=NoteId.parse(str(note_id)) if note_id is not None else None,
        )
    if kind == "replace":
        if set(value) != {
            "kind",
            "artifact",
            "target",
            "expected_hash",
            "expected_note_id",
            "blob",
            "id_migration",
        }:
            raise ValueError("malformed replace")
        from knot_base.domain.changes import IdMigration

        expected = value["expected_note_id"]
        migration_value = value["id_migration"]
        migration = None
        if migration_value is not None:
            if not isinstance(migration_value, dict) or set(migration_value) != {"old", "new"}:
                raise ValueError("malformed id migration")
            migration = IdMigration(
                NoteId.parse(str(migration_value["old"])),
                NoteId.parse(str(migration_value["new"])),
            )
        return Replace(
            artifact=cast("Literal['note', 'attachment', 'original', 'metadata']", value["artifact"]),
            target=VaultRelativePath(str(value["target"])),
            expected_hash=ContentHash(str(value["expected_hash"])),
            expected_note_id=NoteId.parse(str(expected)) if expected is not None else None,
            blob=_blob_from_payload(value["blob"]),
            id_migration=migration,
        )
    if kind in {"move", "archive"}:
        if set(value) != {"kind", "artifact", "source", "source_hash", "source_note_id", "target"}:
            raise ValueError("malformed move/archive")
        note_id = value["source_note_id"]
        parsed = NoteId.parse(str(note_id)) if note_id is not None else None
        artifact = cast("Literal['note', 'attachment', 'original', 'metadata']", value["artifact"])
        source = VaultRelativePath(str(value["source"]))
        source_hash = ContentHash(str(value["source_hash"]))
        target = VaultRelativePath(str(value["target"]))
        if kind == "move":
            return Move(
                artifact=artifact,
                source=source,
                source_hash=source_hash,
                source_note_id=parsed,
                target=target,
            )
        return Archive(
            artifact=artifact,
            source=source,
            source_hash=source_hash,
            source_note_id=parsed,
            target=target,
        )
    if kind == "publish_metadata":
        if set(value) != {"kind", "artifact", "target", "expected_hash", "blob"}:
            raise ValueError("malformed metadata operation")
        expected = value["expected_hash"]
        return PublishMetadata(
            target=VaultRelativePath(str(value["target"])),
            expected_hash=ContentHash(str(expected)) if expected is not None else None,
            blob=_blob_from_payload(value["blob"]),
        )
    raise ValueError("unknown operation kind")


def changeset_to_payload(change: ChangeSet) -> dict[str, object]:
    return {
        "schema_version": change.schema_version,
        "proposal_id": str(change.proposal_id),
        "revision_number": change.revision_number,
        "base_revision": change.base_revision,
        "git_head": change.git_head,
        "policy_digest": change.policy_digest.value,
        "operations": [operation_to_payload(operation) for operation in change.operations],
        "evidence_mappings": [_mapping_payload(mapping) for mapping in change.evidence_mappings],
        "issues": [_issue_payload(issue) for issue in change.issues],
    }


def changeset_from_payload(value: object) -> ChangeSet:
    if not isinstance(value, dict):
        raise ValueError("malformed change set")
    required = {
        "schema_version",
        "proposal_id",
        "revision_number",
        "base_revision",
        "git_head",
        "policy_digest",
        "operations",
        "evidence_mappings",
        "issues",
    }
    if set(value) != required:
        raise ValueError("malformed change set fields")
    operations = value["operations"]
    mappings = value["evidence_mappings"]
    issues = value["issues"]
    if not isinstance(operations, list) or not isinstance(mappings, list) or not isinstance(issues, list):
        raise ValueError("malformed change set arrays")
    change = ChangeSet(
        schema_version=int(value["schema_version"]),
        proposal_id=ProposalId(str(value["proposal_id"])),
        revision_number=int(value["revision_number"]),
        base_revision=Revision(str(value["base_revision"])),
        git_head=str(value["git_head"]),
        policy_digest=ContentHash(str(value["policy_digest"])),
        operations=tuple(operation_from_payload(item) for item in operations),
        evidence_mappings=tuple(_mapping_from_payload(item) for item in mappings),
        issues=tuple(_issue_from_payload(item) for item in issues),
    )
    return change


def _version_payload(envelope: DraftEnvelope) -> dict[str, object]:
    return {
        "proposal_id": str(envelope.version.proposal_id),
        "revision_number": envelope.version.revision_number,
        "digest": envelope.version.digest.value,
    }


def _checkout_payload(binding: CheckoutBinding) -> dict[str, object]:
    return {"fingerprint": binding.fingerprint.value, "device": binding.device, "inode": binding.inode}


def _checkout_from_payload(value: object) -> CheckoutBinding:
    if not isinstance(value, dict) or set(value) != {"fingerprint", "device", "inode"}:
        raise ValueError("malformed checkout binding")
    return CheckoutBinding(
        VaultFp(str(value["fingerprint"])),
        int(value["device"]),
        int(value["inode"]),
    )


def _manifest_from_payload(value: object) -> ReviewManifest:
    if not isinstance(value, dict):
        raise ValueError("malformed review manifest")
    required = {
        "schema_version",
        "compiler_version",
        "parser_version",
        "importer_version",
        "input",
        "subject_ref",
        "subject_path",
        "subject_hash",
        "snapshot_hash",
        "vault_revision",
        "retrieval_generation",
        "inventory_digest",
        "policy_digest",
        "git_head",
        "checkout",
        "assets",
        "outputs",
        "decisions",
        "link_migrations",
        "report_hash",
        "inference",
    }
    if set(value) != required:
        raise ValueError("malformed review manifest")
    inference_value = value["inference"]
    if not isinstance(inference_value, dict) or set(inference_value) != {"level", "requests", "model_family"}:
        raise ValueError("malformed review manifest inference")
    input_value = value["input"]
    if not isinstance(input_value, dict) or set(input_value) != {"kind", "note_id", "identity_mode", "source_id"}:
        raise ValueError("malformed review manifest input")
    raw_subject_path = value["subject_path"]
    subject_path = VaultRelativePath(str(raw_subject_path)) if raw_subject_path is not None else None
    assets_value = value["assets"]
    if not isinstance(assets_value, list):
        raise ValueError("malformed review manifest assets")
    assets: list[AssetExpectation] = []
    for item in assets_value:
        if not isinstance(item, list) or len(item) != 7:
            raise ValueError("malformed review manifest asset")
        raw_hash, diagnostic = item[1], item[6]
        assets.append(
            AssetExpectation(
                path=VaultRelativePath(str(item[0])),
                content_hash=ContentHash(str(raw_hash)) if raw_hash is not None else None,
                size=int(item[2]),
                verified=bool(item[3]),
                opaque=bool(item[4]),
                source_ref=str(item[5]),
                diagnostic=str(diagnostic) if diagnostic is not None else None,
            )
        )
    outputs_value = value["outputs"]
    if not isinstance(outputs_value, list):
        raise ValueError("malformed review manifest outputs")
    outputs = [
        ReviewOutput(
            note_id=NoteId(str(item[0])),
            path=VaultRelativePath(str(item[1])),
            role=cast(NoteRole, str(item[2])),
            content_hash=ContentHash(str(item[3])),
            size=int(item[4]),
            created=bool(item[5]),
        )
        for item in outputs_value
        if isinstance(item, list) and len(item) == 6
    ]
    if len(outputs) != len(outputs_value):
        raise ValueError("malformed review manifest output")
    decisions_value = value["decisions"]
    if not isinstance(decisions_value, list):
        raise ValueError("malformed review manifest decisions")
    decisions = [
        ReviewDecisionRecord(
            action=str(item[0]),
            topic_key=str(item[1]),
            target_note_id=NoteId(str(item[2])) if item[2] is not None else None,
            target_slot=str(item[3]) if item[3] is not None else None,
            reason=str(item[4]),
            origin=str(item[5]),
            status=str(item[6]),
            source_ordinals=tuple(int(value) for value in item[7]),
            evidence_ids=tuple(str(value) for value in item[8]),
        )
        for item in decisions_value
        if isinstance(item, list) and len(item) == 9
    ]
    if len(decisions) != len(decisions_value):
        raise ValueError("malformed review manifest decision")
    migrations_value = value["link_migrations"]
    if not isinstance(migrations_value, list):
        raise ValueError("malformed review manifest link migrations")
    migrations = [
        LinkMigration(
            old_note_id=NoteId(str(item[0])),
            old_path=VaultRelativePath(str(item[1])),
            old_anchor=str(item[2]) if item[2] is not None else None,
            new_note_id=NoteId(str(item[3])) if item[3] is not None else None,
            new_path=VaultRelativePath(str(item[4])),
            new_anchor=str(item[5]) if item[5] is not None else None,
            inbound_site=str(item[6]),
            status=cast(Literal["resolved", "pending", "blocked"], str(item[7])),
        )
        for item in migrations_value
        if isinstance(item, list) and len(item) == 8
    ]
    if len(migrations) != len(migrations_value):
        raise ValueError("malformed review manifest link migration")
    manifest = ReviewManifest(
        schema_version=int(value["schema_version"]),
        compiler_version=str(value["compiler_version"]),
        parser_version=str(value["parser_version"]),
        importer_version=str(value["importer_version"]),
        input_kind=str(input_value["kind"]),
        input_note_id=NoteId(str(input_value["note_id"])) if input_value["note_id"] is not None else None,
        input_identity_mode=str(input_value["identity_mode"]) if input_value["identity_mode"] is not None else None,
        input_source_id=SourceId(str(input_value["source_id"])) if input_value["source_id"] is not None else None,
        subject_ref=str(value["subject_ref"]),
        subject_path=subject_path,
        subject_hash=ContentHash(str(value["subject_hash"])),
        snapshot_hash=ContentHash(str(value["snapshot_hash"])),
        vault_revision=Revision(str(value["vault_revision"])),
        retrieval_generation=str(value["retrieval_generation"]),
        inventory_digest=ContentHash(str(value["inventory_digest"])),
        policy_digest=ContentHash(str(value["policy_digest"])),
        git_head=str(value["git_head"]),
        checkout_binding=_checkout_from_payload(value["checkout"]),
        assets=tuple(assets),
        outputs=tuple(outputs),
        decisions=tuple(decisions),
        link_migrations=tuple(migrations),
        report_hash=ContentHash(str(value["report_hash"])),
        inference_level=str(inference_value["level"]),
        inference_requests=int(inference_value["requests"]),
        inference_model_family=str(inference_value["model_family"]),
        manifest_hash=ContentHash("0" * 64),
    )
    recomputed = review_manifest_hash(manifest)
    return ReviewManifest(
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
        subject_hash=manifest.subject_hash,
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
        manifest_hash=recomputed,
    )


def envelope_to_payload(envelope: DraftEnvelope) -> dict[str, object]:
    payload: dict[str, object] = {
        "schema_version": envelope.schema_version,
        "version": _version_payload(envelope),
        "change": changeset_to_payload(envelope.change),
        "checkout_binding": _checkout_payload(envelope.checkout_binding),
        "retrieval_generation": envelope.retrieval_generation,
        "snapshot_hash": envelope.snapshot_hash.value,
        "report_hash": envelope.report_hash.value,
        "render_manifest": [list(item) for item in envelope.render_manifest],
        "previous_version_digest": (
            envelope.previous_version_digest.value if envelope.previous_version_digest is not None else None
        ),
        "synthetic": envelope.synthetic,
    }
    if envelope.schema_version >= 2:
        if envelope.review_manifest is None:
            raise ValueError("schema 2 draft envelopes require a review manifest")
        payload["review_manifest"] = review_manifest_payload(envelope.review_manifest)
    return payload


def encode_envelope(envelope: DraftEnvelope) -> bytes:
    return canonical_json(envelope_to_payload(envelope)).encode("ascii")


def decode_envelope(raw: bytes, *, limit: int = MAX_ENVELOPE_BYTES) -> DraftEnvelope:
    if len(raw) > limit:
        raise ValueError("draft envelope is too large")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("malformed draft envelope") from exc
    if not isinstance(payload, dict):
        raise ValueError("malformed draft envelope")
    base_required = {
        "schema_version",
        "version",
        "change",
        "checkout_binding",
        "retrieval_generation",
        "snapshot_hash",
        "report_hash",
        "render_manifest",
        "previous_version_digest",
        "synthetic",
    }
    schema_version = payload.get("schema_version")
    if type(schema_version) is not int or schema_version not in SUPPORTED_DRAFT_SCHEMA_VERSIONS:
        raise ValueError("unsupported draft envelope")
    required = base_required | ({"review_manifest"} if schema_version >= 2 else set())
    if set(payload) != required:
        raise ValueError("unsupported draft envelope")
    version_value = payload["version"]
    if not isinstance(version_value, dict) or set(version_value) != {"proposal_id", "revision_number", "digest"}:
        raise ValueError("malformed version")
    from knot_base.domain.changes import ProposalVersion

    version = ProposalVersion(
        ProposalId(str(version_value["proposal_id"])),
        int(version_value["revision_number"]),
        ContentHash(str(version_value["digest"])),
    )
    change = changeset_from_payload(payload["change"])
    if changeset_digest(change) != version.digest:
        raise ValueError("change digest does not match the version")
    checkout = _checkout_from_payload(payload["checkout_binding"])
    manifest_value = payload["render_manifest"]
    if not isinstance(manifest_value, list):
        raise ValueError("malformed render manifest")
    manifest: list[tuple[str, str]] = []
    for item in manifest_value:
        if not isinstance(item, list) or len(item) != 2 or not all(isinstance(part, str) for part in item):
            raise ValueError("malformed render manifest entry")
        manifest.append((item[0], item[1]))
    previous = payload["previous_version_digest"]
    review_manifest = _manifest_from_payload(payload["review_manifest"]) if schema_version >= 2 else None
    envelope = DraftEnvelope(
        schema_version=schema_version,
        version=version,
        change=change,
        checkout_binding=checkout,
        retrieval_generation=str(payload["retrieval_generation"]),
        snapshot_hash=ContentHash(str(payload["snapshot_hash"])),
        report_hash=ContentHash(str(payload["report_hash"])),
        render_manifest=tuple(manifest),
        review_manifest=review_manifest,
        previous_version_digest=ContentHash(str(previous)) if previous is not None else None,
        synthetic=bool(payload["synthetic"]),
    )
    return envelope


def _destination_payload(destination: LineageDestination) -> dict[str, object]:
    return {
        "note_id": str(destination.note_id),
        "path": destination.path.value,
        "start_byte": destination.start_byte,
        "end_byte": destination.end_byte,
        "role": destination.role,
        "element_hash": destination.element_hash.value if destination.element_hash is not None else None,
    }


def _destination_from_payload(value: object) -> LineageDestination:
    if not isinstance(value, dict):
        raise ValueError("malformed lineage destination")
    element_hash = value.get("element_hash")
    return LineageDestination(
        note_id=NoteId.parse(str(value.get("note_id"))),
        path=VaultRelativePath(str(value.get("path"))),
        start_byte=int(value["start_byte"]),
        end_byte=int(value["end_byte"]),
        role=cast("Literal['overview', 'concept', 'method', 'reference']", value.get("role")),
        element_hash=ContentHash(str(element_hash)) if element_hash is not None else None,
    )


def _row_payload(row: LineageRow) -> dict[str, object]:
    return {
        "source_ref": row.source_ref,
        "source_hash": row.source_hash.value,
        "note_id": str(row.note_id) if row.note_id is not None else None,
        "source_id": str(row.source_id) if row.source_id is not None else None,
        "node_id": str(row.node_id) if row.node_id is not None else None,
        "span": _span_payload(row.span),
        "kind": row.kind,
        "element_hash": row.element_hash.value if row.element_hash is not None else None,
        "disposition": row.disposition,
        "destinations": [_destination_payload(destination) for destination in row.destinations],
        "reason": row.reason,
    }


def _row_from_payload(value: object) -> LineageRow:
    if not isinstance(value, dict):
        raise ValueError("malformed lineage row")
    note_id = value.get("note_id")
    source_id = value.get("source_id")
    node_id = value.get("node_id")
    element_hash = value.get("element_hash")
    destinations = value.get("destinations")
    if not isinstance(destinations, list):
        raise ValueError("malformed lineage destinations")
    return LineageRow(
        source_ref=str(value.get("source_ref")),
        source_hash=ContentHash(str(value.get("source_hash"))),
        note_id=NoteId.parse(str(note_id)) if note_id is not None else None,
        source_id=SourceId(str(source_id)) if source_id is not None else None,
        node_id=StructuralNodeId(str(node_id)) if node_id is not None else None,
        span=_span_from_payload(value.get("span")),
        kind=str(value.get("kind")),
        element_hash=ContentHash(str(element_hash)) if element_hash is not None else None,
        disposition=cast(
            "Literal['retained', 'relocated', 'quoted', 'synthesized', 'omitted_with_reason', 'unresolved']",
            value.get("disposition"),
        ),
        destinations=tuple(_destination_from_payload(item) for item in destinations),
        reason=str(value["reason"]) if value.get("reason") is not None else None,
    )


def report_to_payload(report: CoverageReport) -> dict[str, object]:
    return {
        "schema_version": report.schema_version,
        "snapshot_key": str(report.snapshot_key),
        "rows": [_row_payload(row) for row in report.rows],
        "counters": {
            "elements": report.counters.elements,
            "retained": report.counters.retained,
            "relocated": report.counters.relocated,
            "quoted": report.counters.quoted,
            "synthesized": report.counters.synthesized,
            "omitted": report.counters.omitted,
            "unresolved": report.counters.unresolved,
            "protected_bytes": report.counters.protected_bytes,
            "verified_bytes": report.counters.verified_bytes,
            "total_bytes": report.counters.total_bytes,
        },
        "status": report.status,
        "issues": [_issue_payload(issue) for issue in report.issues],
        "report_hash": report.report_hash.value if report.report_hash is not None else None,
    }


def report_from_payload(value: object) -> CoverageReport:
    if not isinstance(value, dict) or value.get("schema_version") != COVERAGE_SCHEMA_VERSION:
        raise ValueError("malformed coverage report")
    rows = value.get("rows")
    counters = value.get("counters")
    issues = value.get("issues")
    if not isinstance(rows, list) or not isinstance(counters, dict) or not isinstance(issues, list):
        raise ValueError("malformed coverage report")
    report = CoverageReport(
        schema_version=COVERAGE_SCHEMA_VERSION,
        snapshot_key=SnapshotKey(ContentHash(str(value.get("snapshot_key")))),
        rows=tuple(_row_from_payload(item) for item in rows),
        counters=CoverageCounters(
            elements=int(counters.get("elements", 0)),
            retained=int(counters.get("retained", 0)),
            relocated=int(counters.get("relocated", 0)),
            quoted=int(counters.get("quoted", 0)),
            synthesized=int(counters.get("synthesized", 0)),
            omitted=int(counters.get("omitted", 0)),
            unresolved=int(counters.get("unresolved", 0)),
            protected_bytes=int(counters.get("protected_bytes", 0)),
            verified_bytes=int(counters.get("verified_bytes", 0)),
            total_bytes=int(counters.get("total_bytes", 0)),
        ),
        status=cast("Literal['verified_bytes', 'needs_review', 'blocked']", value.get("status")),
        issues=tuple(_issue_from_payload(item) for item in issues),
        report_hash=None,
    )
    expected = coverage_report_hash(report)
    declared = value.get("report_hash")
    if declared is not None and str(declared) != expected.value:
        raise ValueError("coverage report hash does not match")
    return CoverageReport(
        schema_version=report.schema_version,
        snapshot_key=report.snapshot_key,
        rows=report.rows,
        counters=report.counters,
        status=report.status,
        issues=report.issues,
        report_hash=expected,
    )


def report_digest(report: CoverageReport) -> ContentHash:
    return coverage_report_hash(report)


__all__ = [
    "MAX_ENVELOPE_BYTES",
    "MAX_REPORT_JSON_BYTES",
    "changeset_from_payload",
    "changeset_to_payload",
    "decode_envelope",
    "encode_envelope",
    "envelope_to_payload",
    "operation_from_payload",
    "operation_to_payload",
    "report_digest",
    "report_from_payload",
    "report_to_payload",
]
