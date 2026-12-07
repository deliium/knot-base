"""Element-level lineage and coverage verification for rendered drafts.

Byte equality proves only mechanical retention. Semantic meaning, opaque attachments and
generated prose stay explicitly unverified; unmapped unique material blocks an actionable
proposal instead of being reported as lossless.
"""

from __future__ import annotations

import re
from typing import Literal, cast

from knot_base.domain.changes import MAX_MAPPINGS, EvidenceMapping
from knot_base.domain.compilation import (
    COVERAGE_SCHEMA_VERSION,
    CompilationSnapshot,
    CoverageCounters,
    CoverageReport,
    CoverageStatus,
    LineageDestination,
    LineageRow,
    RenderDraft,
    coverage_report_hash,
)
from knot_base.domain.identity import SourceId
from knot_base.domain.records import ByteSpan, EvidenceRef
from knot_base.domain.results import Issue, Result, Severity, ok

_EXTERNAL_PREFIXES = ("http://", "https://", "ftp://", "obsidian://", "file://", "data:", "mailto:")
_FOOTNOTE_REF = re.compile(r"\[\^([^\]\s]+)\](?!:)")
_FOOTNOTE_DEF = re.compile(r"(?m)^\[\^([^\]\s]+)\]:")


def _destinations(
    snapshot: CompilationSnapshot,
    rendered: RenderDraft,
    ordinal: int,
    source_bytes: bytes,
) -> tuple[LineageDestination, ...]:
    destinations: list[LineageDestination] = []
    for note in rendered.outputs:
        for piece in note.pieces:
            if piece.kind != "copy" or ordinal not in piece.origin_ordinals:
                continue
            if piece.end_byte > len(note.raw):
                continue
            if note.raw[piece.start_byte : piece.end_byte] != source_bytes:
                continue
            destinations.append(
                LineageDestination(
                    note_id=note.note_id,
                    path=note.path,
                    start_byte=piece.start_byte,
                    end_byte=piece.end_byte,
                    role=note.role,
                    element_hash=piece.element_hash,
                )
            )
    if rendered.archive is not None:
        for piece in rendered.archive.pieces:
            if piece.kind != "copy" or ordinal not in piece.origin_ordinals:
                continue
            if piece.end_byte <= len(rendered.archive.raw) and (
                rendered.archive.raw[piece.start_byte : piece.end_byte] == source_bytes
            ):
                destinations.append(
                    LineageDestination(
                        note_id=rendered.archive.note_id,
                        path=rendered.archive.path,
                        start_byte=piece.start_byte,
                        end_byte=piece.end_byte,
                        role=rendered.archive.role,
                        element_hash=piece.element_hash,
                    )
                )
    unique: dict[tuple[str, int, int], LineageDestination] = {}
    for destination in destinations:
        unique[(str(destination.note_id), destination.start_byte, destination.end_byte)] = destination
    return tuple(unique[key] for key in sorted(unique))


def _disposition(
    snapshot: CompilationSnapshot,
    element_note_id: object,
    destinations: tuple[LineageDestination, ...],
) -> str:
    if not destinations:
        return "unresolved"
    if snapshot.note_id is not None and any(
        destination.note_id == snapshot.note_id and snapshot.path is not None and destination.path == snapshot.path
        for destination in destinations
    ):
        return "retained"
    return "relocated"


def _wikilinks(raw: bytes) -> tuple[str, ...]:
    targets: list[str] = []
    text = raw.decode("utf-8", errors="replace")
    cursor = 0
    while True:
        start = text.find("[[", cursor)
        if start < 0:
            break
        end = text.find("]]", start + 2)
        if end < 0:
            break
        target = text[start + 2 : end].split("|", 1)[0].split("#", 1)[0].strip()
        if target and not target.lower().startswith(_EXTERNAL_PREFIXES):
            targets.append(target)
        cursor = end + 2
    return tuple(sorted(set(targets)))


def evidence_mappings_for(
    snapshot: CompilationSnapshot,
    report: CoverageReport,
) -> tuple[EvidenceMapping, ...]:
    """Project verified exact destinations to the portable ``EvidenceMapping`` subset.

    The richer report keeps quoted, synthesized, omitted and unresolved material; only
    exact-byte retained/relocated/quoted destinations are claimed as preserved.
    """

    mappings: list[EvidenceMapping] = []
    seen: set[tuple[str, str, int, int, str]] = set()
    for row in report.rows:
        if row.disposition not in {"retained", "relocated", "quoted"}:
            continue
        source_id = SourceId(str(row.note_id)) if row.note_id is not None else row.source_id
        if source_id is None:
            continue
        disposition: Literal["preserved", "relocated"] = "relocated" if row.disposition == "relocated" else "preserved"
        source_ref = EvidenceRef(
            source_id=source_id,
            source_hash=row.source_hash,
            locator=ByteSpan(row.span.start_byte, row.span.end_byte),
        )
        for destination in row.destinations:
            key = (
                str(source_id),
                destination.path.value,
                destination.start_byte,
                destination.end_byte,
                disposition,
            )
            if key in seen:
                continue
            seen.add(key)
            mappings.append(
                EvidenceMapping(
                    evidence=source_ref,
                    output_path=destination.path,
                    output_locator=ByteSpan(destination.start_byte, destination.end_byte),
                    disposition=disposition,
                )
            )
            if len(mappings) >= MAX_MAPPINGS:
                return tuple(mappings)
    return tuple(mappings)


def _check_footnotes(rendered: RenderDraft) -> tuple[Issue, ...]:
    issues: list[Issue] = []
    notes = [*rendered.outputs, *([rendered.archive] if rendered.archive is not None else [])]
    for note in notes:
        text = note.raw.decode("utf-8", errors="replace")
        references = set(_FOOTNOTE_REF.findall(text))
        definitions = set(_FOOTNOTE_DEF.findall(text))
        for missing in sorted(references - definitions):
            issues.append(
                Issue(
                    "COMPILER_FOOTNOTE_UNRESOLVED",
                    "blocking",
                    f"{note.note_id}:{missing}",
                )
            )
    return tuple(issues)


def validate_lineage(snapshot: CompilationSnapshot, rendered: RenderDraft) -> Result[CoverageReport]:
    rows: list[LineageRow] = []
    issues: list[Issue] = []
    retained = relocated = quoted = omitted = unresolved = 0
    total_bytes = protected_bytes = verified_bytes = synthesized = 0
    exact_ok = True
    for element in snapshot.top_level():
        source_bytes = snapshot.slice(element)
        total_bytes += len(source_bytes)
        if element.protected:
            protected_bytes += len(source_bytes)
        destinations = _destinations(snapshot, rendered, element.ordinal, source_bytes)
        disposition = _disposition(snapshot, element.note_id, destinations)
        if disposition == "retained":
            retained += 1
            verified_bytes += len(source_bytes)
        elif disposition == "relocated":
            relocated += 1
            verified_bytes += len(source_bytes)
        elif disposition == "quoted":
            quoted += 1
            verified_bytes += len(source_bytes)
        elif disposition == "omitted_with_reason":
            omitted += 1
        else:
            unresolved += 1
            exact_ok = False
            issues.append(Issue("COMPILER_LINEAGE_UNRESOLVED", "blocking", f"element:{element.ordinal}"))
        if element.protected and not destinations and not rendered.no_change:
            exact_ok = False
        rows.append(
            LineageRow(
                source_ref=element.source_ref,
                source_hash=element.source_hash,
                note_id=element.note_id,
                source_id=element.source_id,
                node_id=element.node_id,
                span=element.span,
                kind=element.kind,
                element_hash=element.element_hash,
                disposition=disposition,  # type: ignore[arg-type]
                destinations=destinations,
                reason=None if disposition != "omitted_with_reason" else "explicitly omitted",
            )
        )
    for note in rendered.outputs:
        if not note.raw and note.role != "overview":
            issues.append(Issue("COMPILER_EMPTY_OUTPUT", "blocking", str(note.note_id)))
            exact_ok = False
        try:
            note.raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            issues.append(Issue("COMPILER_INVALID_UTF8", "blocking", str(note.note_id)))
            exact_ok = False
        synthesized += sum(1 for piece in note.pieces if piece.kind == "generated")
    if rendered.archive is not None:
        try:
            rendered.archive.raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            issues.append(Issue("COMPILER_INVALID_UTF8", "blocking", str(rendered.archive.note_id)))
            exact_ok = False
    footnote_issues = _check_footnotes(rendered)
    if footnote_issues:
        exact_ok = False
        issues.extend(footnote_issues)
    if rendered.blocked:
        exact_ok = False
        issues.append(Issue("COMPILER_ARCHIVE_BLOCKED", "blocking", "archive"))
    if rendered.no_change:
        unresolved = 0
        exact_ok = True
        verified_bytes = total_bytes
    if rendered.diagnostics:
        for code in rendered.diagnostics:
            severity: Severity = "blocking" if code in {"ARCHIVE_SELF_LINK_BLOCKED"} else "warning"
            issues.append(Issue(code, severity, None))
    known_targets = {note.path.value for note in rendered.outputs}
    known_targets.update(path.value for path in snapshot.inventory_paths)
    pending_links = False
    for note in rendered.outputs:
        for target in _wikilinks(note.raw):
            if target not in known_targets and target.rsplit("/", 1)[-1] not in {
                path.rsplit("/", 1)[-1] for path in known_targets
            }:
                issues.append(Issue("COMPILER_LINK_UNRESOLVED", "warning", target))
                pending_links = True
    for migration in rendered.link_migrations:
        if migration.status == "blocked":
            exact_ok = False
            issues.append(Issue("COMPILER_LINK_BLOCKED", "blocking", migration.inbound_site))
        elif migration.status == "pending":
            pending_links = True
            issues.append(Issue("COMPILER_LINK_PENDING", "warning", migration.inbound_site))
    asset_review = False
    for asset in rendered.assets:
        if not asset.verified or asset.opaque:
            asset_review = True
            issues.append(Issue("COMPILER_ASSET_UNVERIFIED", "warning", asset.path.value))
    if not snapshot.complete:
        asset_review = True
        issues.append(Issue("COMPILER_INPUT_INCOMPLETE", "warning", snapshot.subject_ref))
    counters = CoverageCounters(
        elements=len(rows),
        retained=retained,
        relocated=relocated,
        quoted=quoted,
        synthesized=synthesized,
        omitted=omitted,
        unresolved=unresolved,
        protected_bytes=protected_bytes,
        verified_bytes=verified_bytes,
        total_bytes=total_bytes,
    )
    if not exact_ok:
        status = "blocked"
    elif asset_review or pending_links or any(issue.severity == "warning" for issue in issues):
        status = "needs_review"
    else:
        status = "verified_bytes"
    report = CoverageReport(
        schema_version=COVERAGE_SCHEMA_VERSION,
        snapshot_key=snapshot.key,
        rows=tuple(rows),
        counters=counters,
        status=cast(CoverageStatus, status),
        issues=tuple(sorted(issues, key=lambda issue: (issue.code, issue.severity, issue.subject_ref or ""))),
        report_hash=None,
    )
    return ok(
        CoverageReport(
            schema_version=report.schema_version,
            snapshot_key=report.snapshot_key,
            rows=report.rows,
            counters=report.counters,
            status=report.status,
            issues=report.issues,
            report_hash=coverage_report_hash(report),
        )
    )


__all__ = ["evidence_mappings_for", "validate_lineage"]
