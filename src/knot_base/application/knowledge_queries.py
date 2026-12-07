"""Read-only knowledge queries: entity resolution, candidates and provenance inspection.

Candidates are inert suggestions. This module never promotes an inferred relation and never
turns a decoded label into approval. Excerpt text is only produced on explicit request.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from knot_base.application.knowledge_snapshot import KnowledgeSnapshot
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.knowledge import (
    ClaimEndpoint,
    Endpoint,
    EvidenceId,
    NoteEndpoint,
    Relation,
    RelationId,
)
from knot_base.domain.limits import MAX_HASH_BYTES, MAX_NOTE_BYTES, MAX_SOURCE_BYTES
from knot_base.domain.links import resolve_wikilink
from knot_base.domain.provenance import (
    Evidence,
    EvidenceCheck,
    Excerpt,
    SourceAnchor,
    render_excerpt,
    validate_evidence,
)
from knot_base.domain.results import Ok
from knot_base.domain.structure import SourceSpan
from knot_base.domain.tree_builder import build_document_tree
from knot_base.ports import GuardedNoteReader, StructuredDocumentParser

ResolutionState = Literal["resolved", "ambiguous", "not_found"]
ResolutionMethod = Literal["uuid", "wikilink", "title", "alias", "prefix", "none"]
InspectionState = Literal["current", "historical", "stale", "missing", "invalid"]

_UUID_LIKE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_PAIR_LIMIT = 20
_SUPPLIED_LIMIT = 50
_QUERY_SPAN = SourceSpan(0, 1, 1, 1, 0, 1)


@dataclass(frozen=True, slots=True)
class EntityResolution:
    state: ResolutionState
    method: ResolutionMethod
    note_id: NoteId | None = None
    candidates: tuple[NoteId, ...] = ()
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class CandidateItem:
    relation: Relation
    evidence_ids: tuple[EvidenceId, ...]


@dataclass(frozen=True, slots=True)
class CandidateRefusal:
    relation_id: RelationId
    code: str


@dataclass(frozen=True, slots=True)
class CandidateReview:
    items: tuple[CandidateItem, ...]
    refusals: tuple[CandidateRefusal, ...] = ()
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class EvidenceInspection:
    state: InspectionState
    evidence: Evidence | None
    check: EvidenceCheck | None = None
    excerpt: Excerpt | None = None
    historical: bool = False
    attachments_missing: tuple[VaultRelativePath, ...] = ()


def _normalize(value: str) -> str:
    return unicodedata.normalize("NFC", value).strip().casefold()


def _attachment_hashes(
    evidence: Evidence,
    reader: GuardedNoteReader,
) -> tuple[dict[VaultRelativePath, ContentHash | None], tuple[VaultRelativePath, ...]]:
    """Hash each cited attachment on the caller's pinned reader.

    A missing or over-limit asset is represented explicitly as ``None`` so validation can
    report it without pretending the citation is intact.
    """

    hashes: dict[VaultRelativePath, ContentHash | None] = {}
    missing: list[VaultRelativePath] = []
    for path in evidence.attachments:
        read = reader.read(path, MAX_HASH_BYTES)
        if isinstance(read, Ok):
            hashes[path] = ContentHash.of_bytes(read.value)
        else:
            hashes[path] = None
            missing.append(path)
    return hashes, tuple(missing)


def _note_candidates(snapshot: KnowledgeSnapshot, normalized: str) -> tuple[NoteId, ...]:
    matched: dict[NoteId, str] = {}
    for note in snapshot.notes:
        keys = [
            key
            for key in (_normalize(note.title), *(_normalize(alias) for alias in note.aliases))
            if key.startswith(normalized)
        ]
        if keys:
            matched[note.id] = min(keys)
    return tuple(sorted(matched, key=lambda note_id: (matched[note_id], note_id.value)))


def resolve_entity(
    snapshot: KnowledgeSnapshot,
    query: str,
    origin_note_id: NoteId | None = None,
) -> EntityResolution:
    """Resolve a typed query deterministically; never guess between ties."""

    value = query.strip()
    if value.startswith("[[") and value.endswith("]]"):
        if origin_note_id is None:
            return EntityResolution("not_found", "wikilink")
        origin = snapshot.note(origin_note_id)
        if origin is None or snapshot.link_context is None:
            return EntityResolution("not_found", "wikilink")
        inner = value[2:-2].split("|", 1)[0]
        target = inner.split("#", 1)[0].strip()
        if not target:
            return EntityResolution("not_found", "wikilink")
        resolved = resolve_wikilink(
            snapshot.link_context,
            snapshot.identity_by_path,
            origin.path,
            target,
            _QUERY_SPAN,
        )
        if resolved.target_kind == "note" and resolved.target_note_id is not None:
            return EntityResolution("resolved", "wikilink", resolved.target_note_id)
        if resolved.target_kind == "ambiguous":
            by_path = dict(snapshot.identity_by_path)
            candidates = tuple(
                sorted({note_id for path in resolved.candidate_paths if (note_id := by_path.get(path)) is not None})
            )
            return EntityResolution("ambiguous", "wikilink", candidates=candidates)
        return EntityResolution("not_found", "wikilink")

    if _UUID_LIKE.match(value):
        try:
            note_id = NoteId.parse(value.lower())
        except ValueError:
            return EntityResolution("not_found", "uuid")
        if snapshot.note(note_id) is None:
            return EntityResolution("not_found", "uuid")
        return EntityResolution("resolved", "uuid", note_id)

    normalized = _normalize(value)
    title_matches = [note.id for note in snapshot.notes if _normalize(note.title) == normalized]
    if len(title_matches) == 1:
        return EntityResolution("resolved", "title", title_matches[0])
    if len(title_matches) > 1:
        return EntityResolution("ambiguous", "title", candidates=tuple(sorted(title_matches)))
    alias_matches = [alias.note_id for alias in snapshot.aliases if _normalize(alias.label) == normalized]
    if len(alias_matches) == 1:
        return EntityResolution("resolved", "alias", alias_matches[0])
    if len(alias_matches) > 1:
        return EntityResolution("ambiguous", "alias", candidates=tuple(sorted(set(alias_matches))))
    if len(normalized) < 3:
        return EntityResolution("not_found", "none")
    candidates = _note_candidates(snapshot, normalized)
    truncated = len(candidates) > _PAIR_LIMIT
    return EntityResolution("not_found", "prefix", candidates=candidates[:_PAIR_LIMIT], truncated=truncated)


def _adjacent(snapshot: KnowledgeSnapshot, relation: Relation, endpoint: Endpoint) -> bool:
    if relation.source == endpoint or relation.target == endpoint:
        return True
    if isinstance(endpoint, NoteEndpoint):
        claim_notes = snapshot.claim_notes()
        for item in (relation.source, relation.target):
            if isinstance(item, ClaimEndpoint) and claim_notes.get(item.id) == endpoint.id:
                return True
    return False


def _proposal_valid(snapshot: KnowledgeSnapshot, relation: Relation, existing: set[str]) -> str | None:
    if relation.status != "inferred":
        return "unsupported_candidate_status"
    if relation.publication.state != "unreviewed":
        return "candidate_must_be_unreviewed"
    if not relation.evidence_ids:
        return "missing_evidence"
    if relation.id.value in existing:
        return "duplicate_relation_id"
    note_ids = {note.id for note in snapshot.notes}
    claim_ids = {claim.id for claim in snapshot.claims}
    for endpoint in (relation.source, relation.target):
        if isinstance(endpoint, NoteEndpoint):
            if endpoint.id not in note_ids:
                return "missing_endpoint"
        elif endpoint.id not in claim_ids:
            return "missing_endpoint"
    names = {item.id.value for item in snapshot.evidence if item.id.value in {e.value for e in relation.evidence_ids}}
    if len(names) != len(relation.evidence_ids):
        return "missing_evidence"
    for evidence in snapshot.evidence:
        if evidence.id in relation.evidence_ids and snapshot.state_of("evidence", evidence.id.value) not in {
            "confirmed",
            "candidate",
        }:
            return "invalid_evidence"
    return None


def review_candidates(
    snapshot: KnowledgeSnapshot,
    endpoint: Endpoint,
    limit: int = _PAIR_LIMIT,
    proposals: tuple[Relation, ...] = (),
) -> CandidateReview:
    if type(limit) is not int or not 1 <= limit <= _SUPPLIED_LIMIT:
        raise ValueError("candidate limit is out of range")
    if len(proposals) > _SUPPLIED_LIMIT:
        raise ValueError("too many candidate proposals")
    items: list[CandidateItem] = [
        CandidateItem(relation, relation.evidence_ids)
        for relation in snapshot.candidate_relations()
        if _adjacent(snapshot, relation, endpoint)
    ]
    existing = {relation.id.value for relation in snapshot.relations}
    refusals: list[CandidateRefusal] = []
    for proposal in proposals:
        problem = _proposal_valid(snapshot, proposal, existing)
        if problem is not None:
            refusals.append(CandidateRefusal(proposal.id, problem))
            continue
        existing.add(proposal.id.value)
        if _adjacent(snapshot, proposal, endpoint):
            items.append(CandidateItem(proposal, proposal.evidence_ids))
    items.sort(key=lambda item: item.relation.id.value)
    truncated = len(items) > limit
    return CandidateReview(tuple(items[:limit]), tuple(refusals), truncated)


def inspect_evidence(
    snapshot: KnowledgeSnapshot,
    evidence_id: EvidenceId,
    *,
    include_excerpt: bool,
    reader: GuardedNoteReader,
    parser: StructuredDocumentParser,
) -> EvidenceInspection:
    evidence = snapshot.evidence_item(evidence_id)
    if evidence is None:
        return EvidenceInspection("missing", None)
    attachments, missing_attachments = _attachment_hashes(evidence, reader)
    anchor = evidence.anchor
    if isinstance(anchor, SourceAnchor):
        source = snapshot.source(anchor.source_id)
        if source is None:
            return EvidenceInspection("missing", evidence, attachments_missing=missing_attachments)
        path = source.archive_path
        if path is None and hasattr(source.origin, "path"):
            path = source.origin.path
        if path is None:
            return EvidenceInspection("missing", evidence, attachments_missing=missing_attachments)
        read = reader.read(path, MAX_SOURCE_BYTES)
        raw = read.value if isinstance(read, Ok) else None
        check = validate_evidence(evidence, raw, None, attachments)
        excerpt = (
            render_excerpt(evidence, raw)
            if include_excerpt and raw is not None and check.state in {"current", "historical"}
            else None
        )
        return EvidenceInspection(
            "historical" if check.state == "historical" else check.state,
            evidence,
            check,
            excerpt,
            historical=check.state == "historical",
            attachments_missing=missing_attachments,
        )

    note_path = next((path for note_id, path in snapshot.note_paths if note_id == anchor.note_id), None)
    if note_path is None:
        return EvidenceInspection("missing", evidence, attachments_missing=missing_attachments)
    read = reader.read(note_path, MAX_NOTE_BYTES)
    if not isinstance(read, Ok):
        return EvidenceInspection("missing", evidence, attachments_missing=missing_attachments)
    raw = read.value
    parsed = parser.parse_document(note_path, raw)
    tree = None
    if isinstance(parsed, Ok):
        built = build_document_tree(parsed.value, raw, anchor.note_id)
        tree = built.tree
    if anchor.binding == "archive" and tree is not None and tree.raw_hash != anchor.snapshot_hash:
        archive = VaultRelativePath(f".knowledge/originals/sha256/{anchor.snapshot_hash.value}")
        archived = reader.read(archive, MAX_NOTE_BYTES)
        if isinstance(archived, Ok):
            archived_doc = parser.parse_document(archive, archived.value)
            if isinstance(archived_doc, Ok):
                built = build_document_tree(archived_doc.value, archived.value, anchor.note_id)
                if built.tree is not None:
                    raw = archived.value
                    tree = built.tree
    check = validate_evidence(evidence, raw, tree, attachments)
    excerpt = render_excerpt(evidence, raw) if include_excerpt and check.state in {"current", "historical"} else None
    return EvidenceInspection(
        "historical" if check.state == "historical" else check.state,
        evidence,
        check,
        excerpt,
        historical=check.state == "historical",
        attachments_missing=missing_attachments,
    )


__all__ = [
    "CandidateItem",
    "CandidateRefusal",
    "CandidateReview",
    "EntityResolution",
    "EvidenceInspection",
    "inspect_evidence",
    "resolve_entity",
    "review_candidates",
]
