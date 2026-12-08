"""Deterministic human review projections, Markdown diffs and explicit subsets."""

from __future__ import annotations

import difflib
import hashlib
import json

from knot_base.application.proposal_validation import ValidatedReview
from knot_base.domain.identity import ContentHash
from knot_base.domain.results import Result, err, ok
from knot_base.domain.review_projection import (
    MAX_DIFF_BYTES,
    REVIEW_PROJECTION_VERSION,
    OperationSummary,
    ReviewProjection,
)
from knot_base.domain.reviewed_changes import (
    FileEffect,
    ReviewedChangeSet,
    ReviewedOperation,
    make_operation,
    review_digest,
)


def _safe_text(value: str) -> str:
    return "".join(
        character if character in {"\n", "\t"} or 0x20 <= ord(character) <= 0x7E or ord(character) >= 0xA0 else "?"
        for character in value
    )


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def project_review(validated: ValidatedReview) -> Result[ReviewProjection]:
    change = validated.change
    preimages = dict(validated.preimages)
    postimages = dict(validated.postimages)
    diff_parts: list[str] = []
    total = 0
    for operation in change.operations:
        key = str(operation.ordinal)
        rendered = _operation_diff(operation, preimages.get(key), postimages.get(key))
        total += len(rendered.encode("utf-8"))
        if total > MAX_DIFF_BYTES:
            return err("REVIEW_LIMIT")
        diff_parts.append(rendered)
    diff = _safe_text("".join(diff_parts))
    summaries = tuple(OperationSummary.from_operation(operation) for operation in change.operations)
    new_notes = tuple(
        str(operation.after.note_id)
        for operation in change.operations
        if operation.kind == "CREATE" and operation.after is not None and operation.after.note_id is not None
    )
    changed_notes = tuple(
        str(operation.after.note_id)
        for operation in change.operations
        if operation.kind in {"EDIT", "RELINK"} and operation.after is not None and operation.after.note_id is not None
    )
    assets = tuple(
        (operation.after.path.value, operation.after.content_hash.value)
        for operation in change.operations
        if operation.after is not None and operation.after.artifact in {"attachment", "original"}
    )
    projection = ReviewProjection(
        schema_version=REVIEW_PROJECTION_VERSION,
        proposal_id=str(change.proposal_id),
        revision_number=change.revision_number,
        review_digest=validated.digest,
        origin_kind=change.origin_kind,
        origin_ref=change.origin_ref,
        scope=validated.scope,
        operations=summaries,
        new_notes=new_notes,
        changed_notes=changed_notes,
        assets=assets,
        acknowledgements=validated.acknowledgements,
        risks=validated.warnings,
        checks=validated.checks,
        diff=diff,
        projection_digest=ContentHash("0" * 64),
    )
    return ok(
        ReviewProjection(
            schema_version=projection.schema_version,
            proposal_id=projection.proposal_id,
            revision_number=projection.revision_number,
            review_digest=projection.review_digest,
            origin_kind=projection.origin_kind,
            origin_ref=projection.origin_ref,
            scope=projection.scope,
            operations=projection.operations,
            new_notes=projection.new_notes,
            changed_notes=projection.changed_notes,
            assets=projection.assets,
            acknowledgements=projection.acknowledgements,
            risks=projection.risks,
            checks=projection.checks,
            diff=projection.diff,
            projection_digest=_projection_digest(projection),
        )
    )


def _operation_diff(operation: ReviewedOperation, before: bytes | None, after: bytes | None) -> str:
    header = f"=== {operation.ordinal}: {operation.kind} {operation.artifact} {operation.target.value}\n"
    if before is None and after is None:
        return f"{header}(no content)\n"
    if operation.kind in {"DELETE"}:
        assert before is not None
        return (
            f"{header}--- a/{operation.target.value}\n+++ /dev/null\n"
            f"- deleted sha256={_sha(before)} size={len(before)}\n"
        )
    if after is None:
        return header
    try:
        before_text = before.decode("utf-8") if before is not None else ""
        after_text = after.decode("utf-8")
    except UnicodeDecodeError:
        return (
            f"{header}binary sha256={_sha(after)} size={len(after)}"
            + (f" before_sha256={_sha(before)}" if before is not None else "")
            + "\n"
        )
    if operation.kind in {"MOVE", "ARCHIVE"}:
        return f"{header}byte-identical relocation sha256={_sha(after)} size={len(after)}\n"
    if operation.kind in {"CREATE", "ATTACH", "PUBLISH_METADATA"} and before is None:
        return f"{header}+++ b/{operation.target.value}\n+ new file sha256={_sha(after)} size={len(after)}\n"
    diff = difflib.unified_diff(
        before_text.splitlines(keepends=True),
        after_text.splitlines(keepends=True),
        fromfile=f"a/{operation.target.value}",
        tofile=f"b/{operation.target.value}",
        lineterm="\n",
    )
    return header + "".join(diff)


def _projection_payload(projection: ReviewProjection) -> dict[str, object]:
    return {
        "schema_version": projection.schema_version,
        "proposal_id": projection.proposal_id,
        "revision_number": projection.revision_number,
        "review_digest": projection.review_digest.value,
        "origin": {"kind": projection.origin_kind, "ref": projection.origin_ref},
        "scope": list(projection.scope),
        "operations": [
            {
                "ordinal": item.ordinal,
                "op_id": item.op_id,
                "kind": item.kind,
                "artifact": item.artifact,
                "target": item.target,
                "note_id": item.note_id,
                "before_hash": item.before_hash,
                "after_hash": item.after_hash,
                "destructive": item.destructive,
            }
            for item in projection.operations
        ],
        "new_notes": list(projection.new_notes),
        "changed_notes": list(projection.changed_notes),
        "assets": [list(item) for item in projection.assets],
        "acknowledgements": list(projection.acknowledgements),
        "risks": list(projection.risks),
        "checks": list(projection.checks),
        "diff": projection.diff,
    }


def _projection_digest(projection: ReviewProjection) -> ContentHash:
    encoded = json.dumps(
        _projection_payload(projection),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")
    return ContentHash(hashlib.sha256(b"knot-base:review-projection:v1\x00" + encoded).hexdigest())


def projection_from_payload(payload: dict[str, object]) -> Result[ReviewProjection]:
    try:
        raw_operations = payload["operations"]
        if not isinstance(raw_operations, list):
            return err("IO_FAILURE")
        operations = tuple(
            OperationSummary(
                ordinal=int(str(item["ordinal"])),
                op_id=str(item["op_id"]),
                kind=str(item["kind"]),
                artifact=str(item["artifact"]),
                target=str(item["target"]),
                note_id=str(item["note_id"]) if item.get("note_id") is not None else None,
                before_hash=str(item["before_hash"]) if item.get("before_hash") is not None else None,
                after_hash=str(item["after_hash"]) if item.get("after_hash") is not None else None,
                destructive=bool(item["destructive"]),
            )
            for item in raw_operations
            if isinstance(item, dict)
        )

        def strings(value: object) -> tuple[str, ...]:
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise ValueError("malformed projection list")
            return tuple(value)

        def assets(value: object) -> tuple[tuple[str, str], ...]:
            if not isinstance(value, list):
                raise ValueError("malformed projection assets")
            result: list[tuple[str, str]] = []
            for item in value:
                if not isinstance(item, list) or len(item) != 2:
                    raise ValueError("malformed projection asset")
                result.append((str(item[0]), str(item[1])))
            return tuple(result)

        origin = payload["origin"]
        if not isinstance(origin, dict):
            raise ValueError("malformed projection origin")
        projection = ReviewProjection(
            schema_version=int(str(payload["schema_version"])),
            proposal_id=str(payload["proposal_id"]),
            revision_number=int(str(payload["revision_number"])),
            review_digest=ContentHash(str(payload["review_digest"])),
            origin_kind=str(origin["kind"]),
            origin_ref=str(origin["ref"]),
            scope=strings(payload["scope"]),
            operations=operations,
            new_notes=strings(payload["new_notes"]),
            changed_notes=strings(payload["changed_notes"]),
            assets=assets(payload["assets"]),
            acknowledgements=strings(payload["acknowledgements"]),
            risks=strings(payload["risks"]),
            checks=strings(payload["checks"]),
            diff=str(payload["diff"]),
            projection_digest=ContentHash("0" * 64),
        )
    except (KeyError, TypeError, ValueError, IndexError):
        return err("IO_FAILURE")
    expected = _projection_digest(projection)
    return ok(
        ReviewProjection(
            schema_version=projection.schema_version,
            proposal_id=projection.proposal_id,
            revision_number=projection.revision_number,
            review_digest=projection.review_digest,
            origin_kind=projection.origin_kind,
            origin_ref=projection.origin_ref,
            scope=projection.scope,
            operations=projection.operations,
            new_notes=projection.new_notes,
            changed_notes=projection.changed_notes,
            assets=projection.assets,
            acknowledgements=projection.acknowledgements,
            risks=projection.risks,
            checks=projection.checks,
            diff=projection.diff,
            projection_digest=expected,
        )
    )


def select_subset(change: ReviewedChangeSet, excluded_op_ids: frozenset[str]) -> Result[ReviewedChangeSet]:
    if not excluded_op_ids:
        return err("INVALID_ARGUMENT")
    removed = {
        operation.ordinal
        for operation in change.operations
        if operation.op_id is not None and operation.op_id.value in excluded_op_ids
    }
    if len(removed) != len(excluded_op_ids):
        return err("INVALID_ARGUMENT")
    remaining = [operation for operation in change.operations if operation.ordinal not in removed]
    if not remaining:
        return err("INVALID_ARGUMENT")
    operations = tuple(
        make_operation(
            f"{change.origin_ref}#subset-{review_digest(change).value[:8]}",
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
        for index, operation in enumerate(remaining)
    )
    risks = tuple(sorted({*change.risks, f"reviewed subset of revision {change.revision_number}"}))
    return ok(
        ReviewedChangeSet(
            schema_version=2,
            proposal_id=change.proposal_id,
            revision_number=change.revision_number + 1,
            base_revision=change.base_revision,
            git_head=change.git_head,
            policy_digest=change.policy_digest,
            checkout=change.checkout,
            origin_kind=change.origin_kind,
            origin_ref=f"{change.origin_ref}#subset-{review_digest(change).value[:8]}",
            origin_digest=change.origin_digest,
            retrieval_generation=change.retrieval_generation,
            inventory_digest=change.inventory_digest,
            review_manifest_hash=change.review_manifest_hash,
            operations=operations,
            evidence_mappings=tuple(
                mapping
                for mapping in change.evidence_mappings
                if mapping.output_path is None or mapping.output_path.value in _subset_scope(operations)
            ),
            assets=change.assets,
            issues=change.issues,
            risks=risks,
        )
    )


def _subset_scope(operations: tuple[ReviewedOperation, ...]) -> frozenset[str]:
    paths: set[str] = set()
    for operation in operations:
        for effect in (operation.before, operation.after):
            if isinstance(effect, FileEffect):
                paths.add(effect.path.value)
    return frozenset(paths)


def projection_payload(projection: ReviewProjection) -> dict[str, object]:
    return _projection_payload(projection)


__all__ = [
    "MAX_DIFF_BYTES",
    "REVIEW_PROJECTION_VERSION",
    "OperationSummary",
    "ReviewProjection",
    "project_review",
    "projection_from_payload",
    "projection_payload",
    "select_subset",
]
