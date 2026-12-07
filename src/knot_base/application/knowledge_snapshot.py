"""Assemble and lint a read-only knowledge snapshot from the authoritative vault.

The snapshot is derived data. It never writes, never fetches a source over the network and
never treats a decoded label as approval authority. Canonical Markdown and portable
records remain the source of truth; callers may rebuild this snapshot at any time.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Literal, cast

from knot_base.domain.diagnostics import Diagnostic, DiagnosticBag, DiagnosticCode
from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.knowledge import (
    NOTE_KINDS,
    Claim,
    ClaimDigest,
    Decision,
    EntityAlias,
    EvidenceDigest,
    EvidenceId,
    KnowledgeTrail,
    Note,
    Policy,
    Relation,
    RelationId,
    TemporalContext,
    TrailStep,
)
from knot_base.domain.knowledge_codec import (
    LegacyView,
    RecordRefusal,
    TypedRecord,
    claim_binding_digest,
    decode_record,
    record_type_of,
    subject_digest,
)
from knot_base.domain.limits import (
    MAX_KNOWLEDGE_IR_ITEMS,
    MAX_KNOWLEDGE_NOTES,
    MAX_NOTE_BYTES,
    MAX_SOURCE_BYTES,
)
from knot_base.domain.links import (
    LinkContext,
    build_link_context,
    resolve_links,
    resolve_wikilink,
)
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.provenance import (
    Evidence,
    ProvenanceEvent,
    Source,
    SourceAnchor,
    TransformationMap,
    VaultPathOrigin,
    validate_evidence,
)
from knot_base.domain.results import Ok, Result, err, ok
from knot_base.domain.structure import DocumentTree
from knot_base.domain.tree_builder import build_document_tree
from knot_base.domain.vault import InventoryRules, VaultInventory
from knot_base.ports import GuardedNoteReader, PinnedKnowledgeReadSession, StructuredDocumentParser

SNAPSHOT_SCHEMA_VERSION = 1
KnowledgeClass = Literal["confirmed", "candidate", "history", "quarantined"]
ClassificationKind = Literal["note", "claim", "relation", "evidence", "source", "decision", "trail"]

_TRAIL_ITEM = re.compile(
    r"^\s*(?P<number>\d+)\.\s+\[\[(?P<target>[^\]|#]+)(?:#[^\]]*)?\]\]\s+[—-]\s+"
    r"(?P<explanation>.*?)(?P<markers>(?:\s+\[evidence:[0-9a-fA-F-]{36}\])+)\s*$"
)
_EVIDENCE_MARKER = re.compile(r"\[evidence:([0-9a-fA-F-]{36})\]")


@dataclass(frozen=True, slots=True)
class RecordInput:
    kind: Literal["vault", "interchange"] = "vault"
    records: tuple[tuple[VaultRelativePath, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Classification:
    kind: ClassificationKind
    identifier: str
    state: KnowledgeClass


@dataclass(frozen=True, slots=True)
class KnowledgeSnapshot:
    revision: ContentHash
    content_digest: ContentHash
    notes: tuple[Note, ...]
    claims: tuple[Claim, ...]
    relations: tuple[Relation, ...]
    evidence: tuple[Evidence, ...]
    decisions: tuple[Decision, ...]
    sources: tuple[Source, ...]
    transformations: tuple[TransformationMap, ...]
    events: tuple[ProvenanceEvent, ...]
    trails: tuple[KnowledgeTrail, ...]
    aliases: tuple[EntityAlias, ...]
    policies: tuple[str, ...]
    classifications: tuple[Classification, ...]
    diagnostics: tuple[Diagnostic, ...]
    complete: bool
    link_context: LinkContext | None = None
    identity_by_path: tuple[tuple[VaultRelativePath, NoteId], ...] = ()
    note_paths: tuple[tuple[NoteId, VaultRelativePath], ...] = ()
    # Opt-in retrieval projection. The default knowledge API keeps no raw payloads.
    retrieval_ready: bool = False
    note_bytes: tuple[tuple[NoteId, bytes], ...] = ()
    trees: tuple[DocumentTree, ...] = ()
    asset_hashes: tuple[tuple[VaultRelativePath, ContentHash], ...] = ()
    evidence_states: tuple[tuple[str, str], ...] = ()
    source_bytes: tuple[tuple[str, bytes], ...] = ()

    def note(self, note_id: NoteId) -> Note | None:
        return next((item for item in self.notes if item.id == note_id), None)

    def note_by_path(self, path: VaultRelativePath) -> Note | None:
        return next((item for item in self.notes if item.path == path), None)

    def claim(self, claim_id: object) -> Claim | None:
        return next((item for item in self.claims if item.id == claim_id), None)

    def evidence_item(self, evidence_id: EvidenceId) -> Evidence | None:
        return next((item for item in self.evidence if item.id == evidence_id), None)

    def decision(self, decision_id: object) -> Decision | None:
        return next((item for item in self.decisions if item.id == decision_id), None)

    def source(self, source_id: object) -> Source | None:
        return next((item for item in self.sources if item.ref.id == source_id), None)

    def relation(self, relation_id: RelationId) -> Relation | None:
        return next((item for item in self.relations if item.id == relation_id), None)

    def state_of(self, kind: ClassificationKind, identifier: str) -> KnowledgeClass | None:
        return next(
            (item.state for item in self.classifications if item.kind == kind and item.identifier == identifier),
            None,
        )

    def confirmed_relations(self) -> tuple[Relation, ...]:
        return tuple(item for item in self.relations if self.state_of("relation", item.id.value) == "confirmed")

    def candidate_relations(self) -> tuple[Relation, ...]:
        return tuple(item for item in self.relations if self.state_of("relation", item.id.value) == "candidate")

    def confirmed_claims(self) -> tuple[Claim, ...]:
        return tuple(item for item in self.claims if self.state_of("claim", item.id.value) == "confirmed")

    def claim_notes(self) -> dict[object, NoteId]:
        return {item.id: item.note_id for item in self.claims}


def _add(bag: DiagnosticBag, code: str, severity: str, path: VaultRelativePath | None, subject: str | None) -> None:
    bag.add(
        Diagnostic(
            code=cast_code(code),
            severity=severity,  # type: ignore[arg-type]
            path=path,
            subject_ref=subject,
        )
    )


def cast_code(code: str) -> DiagnosticCode:
    return code  # type: ignore[return-value]


def _frontmatter_values(document: MarkdownDocument, raw: bytes) -> dict[str, object]:
    parsed = parse_frontmatter(raw).frontmatter
    values: dict[str, object] = {}
    for entry in parsed.entries:
        if entry.key in values:
            values[entry.key] = ("duplicate",)
            continue
        if entry.kind == "scalar":
            values[entry.key] = entry.scalar
        elif entry.kind == "sequence":
            values[entry.key] = entry.items
        elif entry.kind == "null":
            values[entry.key] = None
        else:
            values[entry.key] = ("unsupported",)
    return values


def _note_from_document(
    entry_path: VaultRelativePath,
    raw: bytes,
    note_id: NoteId,
    document: MarkdownDocument,
    bag: DiagnosticBag,
) -> Note | None:
    values = _frontmatter_values(document, raw)
    if values.get("id") == ("duplicate",) or values.get("type") == ("duplicate",):
        _add(bag, "frontmatter_duplicate_key", "warning", entry_path, "id-or-type")
        return None
    schema = values.get("kb_schema")
    if schema is not None and schema != "2":
        _add(bag, "unsupported_knowledge_schema", "warning", entry_path, str(schema))
        return None
    title_value = values.get("title")
    title = (
        title_value
        if isinstance(title_value, str) and title_value.strip()
        else entry_path.value.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    )
    type_value = values.get("type")
    if isinstance(type_value, str) and type_value in NOTE_KINDS:
        kind = type_value
    elif schema is None and (type_value is None or type_value == "reference"):
        kind = "reference"
    elif schema is None:
        _add(bag, "invalid_knowledge_record", "warning", entry_path, "unknown_note_type")
        return None
    else:
        _add(bag, "invalid_knowledge_record", "warning", entry_path, "missing_note_type")
        return None
    aliases_raw = values.get("aliases")
    aliases: tuple[str, ...] = ()
    if isinstance(aliases_raw, tuple) and aliases_raw and aliases_raw[0] != "unsupported":
        aliases = tuple(str(item).strip() for item in aliases_raw if str(item).strip())
    try:
        return Note(
            id=note_id,
            kind=kind,  # type: ignore[arg-type]
            title=title,
            path=entry_path,
            snapshot_hash=ContentHash.of_bytes(raw),
            aliases=aliases,
        )
    except ValueError as exc:
        _add(bag, "invalid_knowledge_record", "warning", entry_path, type(exc).__name__)
        return None


def _read_inventory_entry(
    reader: GuardedNoteReader, entry_path: VaultRelativePath, expected: ContentHash | None, limit: int
) -> Result[bytes]:
    read = reader.read(entry_path, limit)
    if not isinstance(read, Ok):
        return read
    if expected is not None and ContentHash.of_bytes(read.value) != expected:
        return err("STALE_REVISION")
    return read


def _typed_records(
    inventory: VaultInventory,
    reader: GuardedNoteReader,
    record_input: RecordInput,
    bag: DiagnosticBag,
) -> tuple[tuple[TypedRecord, bytes, VaultRelativePath], ...]:
    records: list[tuple[TypedRecord, bytes, VaultRelativePath]] = []
    if record_input.kind == "interchange":
        for path, raw_text in record_input.records:
            raw = raw_text.encode("utf-8")
            outcome = decode_record(path, raw)
            if isinstance(outcome, LegacyView):
                _add(bag, "legacy_record_needs_review", "info", path, outcome.record_type)
            elif isinstance(outcome, RecordRefusal):
                _add(bag, cast_code(outcome.code), "warning", path, outcome.detail)
            else:
                records.append((outcome, raw, path))
        return tuple(records)

    by_path = {entry.path.value: entry for entry in inventory.entries}
    paths = sorted(
        entry.path for entry in inventory.entries if entry.kind == "metadata" and entry.path.value.endswith(".json")
    )
    for path in paths:
        entry = by_path[path.value]
        if not (path.value == ".knowledge/policy.json" or path.value.startswith(".knowledge/")):
            continue
        read = _read_inventory_entry(reader, path, entry.content_hash, 256 * 1024 + 1)
        if not isinstance(read, Ok):
            if read.error.code != "NOT_FOUND":
                _add(bag, "invalid_knowledge_record", "warning", path, read.error.code)
            continue
        outcome = decode_record(path, read.value)
        if isinstance(outcome, LegacyView):
            _add(bag, "legacy_record_needs_review", "info", path, outcome.record_type)
        elif isinstance(outcome, RecordRefusal):
            _add(bag, cast_code(outcome.code), "warning", path, outcome.detail)
        else:
            records.append((outcome, read.value, path))
    return tuple(records)


def _classify_notes(
    inventory: VaultInventory,
    reader: GuardedNoteReader,
    parser: StructuredDocumentParser,
    bag: DiagnosticBag,
) -> tuple[
    tuple[Note, ...],
    dict[str, bytes],
    dict[str, MarkdownDocument],
    dict[str, DocumentTree],
    dict[VaultRelativePath, NoteId],
]:
    notes: list[Note] = []
    raw_by_path: dict[str, bytes] = {}
    documents: dict[str, MarkdownDocument] = {}
    trees: dict[str, DocumentTree] = {}
    identity_by_path: dict[VaultRelativePath, NoteId] = {}
    note_entries = [entry for entry in inventory.entries if entry.kind == "note"]
    if len(note_entries) > MAX_KNOWLEDGE_NOTES:
        raise ValueError("knowledge_limit")
    provisional: list[tuple[Note, DocumentTree]] = []
    ir_items = 0
    for entry in note_entries:
        read = _read_inventory_entry(reader, entry.path, entry.content_hash, MAX_NOTE_BYTES)
        if not isinstance(read, Ok):
            _add(bag, "unreadable_file", "warning", entry.path, read.error.code)
            continue
        raw = read.value
        parsed = parser.parse_document(entry.path, raw)
        if not isinstance(parsed, Ok):
            _add(bag, "unreadable_file", "warning", entry.path, parsed.error.code)
            continue
        document = parsed.value
        values = _frontmatter_values(document, raw)
        raw_id = values.get("id")
        if not isinstance(raw_id, str):
            _add(bag, "missing_note_id", "warning", entry.path, None)
            continue
        try:
            note_id = NoteId.parse(raw_id)
        except ValueError:
            _add(bag, "non_uuid_note_id", "warning", entry.path, raw_id)
            continue
        note = _note_from_document(entry.path, raw, note_id, document, bag)
        if note is None:
            continue
        built = build_document_tree(document, raw, note_id)
        if built.tree is None:
            _add(bag, "empty_document", "info", entry.path, None)
            continue
        ir_items += (
            len(document.blocks) + len(document.headings) + len(document.block_anchors) + len(document.inline_refs)
        )
        if ir_items > MAX_KNOWLEDGE_IR_ITEMS:
            raise ValueError("knowledge_limit")
        provisional.append((note, built.tree))
        raw_by_path[entry.path.value] = raw
        documents[entry.path.value] = document

    groups: dict[str, list[Note]] = {}
    for note, _tree in provisional:
        groups.setdefault(note.id.value, []).append(note)
    for raw_id, members in groups.items():
        if len(members) > 1:
            for member in members:
                _add(bag, "duplicate_note_id", "blocking", member.path, raw_id)
    for note, tree in provisional:
        if len(groups[note.id.value]) > 1:
            continue
        notes.append(note)
        trees[note.path.value] = tree
        identity_by_path[note.path] = note.id
    notes.sort(key=lambda item: item.path.value)
    return tuple(notes), raw_by_path, documents, trees, identity_by_path


def _source_bytes(
    source: Source,
    reader: GuardedNoteReader,
    inventory: VaultInventory,
) -> bytes | None:
    entries = {entry.path.value for entry in inventory.entries}
    archive = source.archive_path
    if archive is not None and archive.value in entries:
        read = reader.read(archive, source.ref.size + 1)
        if isinstance(read, Ok):
            return read.value
        return None
    if isinstance(source.origin, VaultPathOrigin):
        read = reader.read(source.origin.path, source.ref.size + 1)
        if isinstance(read, Ok):
            return read.value
    return None


def _validate_evidence_items(
    evidence: tuple[Evidence, ...],
    sources: dict[str, Source],
    note_raw: dict[str, bytes],
    note_trees: dict[str, DocumentTree],
    reader: GuardedNoteReader,
    parser: StructuredDocumentParser,
    inventory: VaultInventory,
    bag: DiagnosticBag,
) -> dict[str, str]:
    attachment_hashes = {
        entry.path: entry.content_hash
        for entry in inventory.entries
        if entry.kind in {"attachment", "original"} and entry.content_hash is not None
    }
    path_by_note = {tree.note_id.value: path for path, tree in note_trees.items()}
    states: dict[str, str] = {}
    for item in evidence:
        anchor = item.anchor
        if isinstance(anchor, SourceAnchor):
            source = sources.get(str(anchor.source_id))
            if source is None:
                _add(bag, "invalid_evidence", "warning", None, item.id.value)
                states[item.id.value] = "missing"
                continue
            raw = _source_bytes(source, reader, inventory)
            check = validate_evidence(item, raw, None, attachment_hashes)
        else:
            path = path_by_note.get(anchor.note_id.value)
            raw = note_raw.get(path, b"") if path is not None else None
            tree = note_trees.get(path) if path is not None else None
            if anchor.binding == "archive" and path is not None:
                current_hash = ContentHash.of_bytes(raw) if raw is not None else None
                if current_hash != anchor.snapshot_hash:
                    archive = VaultRelativePath(f".knowledge/originals/sha256/{anchor.snapshot_hash.value}")
                    read = reader.read(archive, MAX_NOTE_BYTES)
                    if isinstance(read, Ok):
                        parsed = parser.parse_document(VaultRelativePath(path), read.value)
                        if isinstance(parsed, Ok):
                            built = build_document_tree(parsed.value, read.value, anchor.note_id)
                            if built.tree is not None:
                                raw = read.value
                                tree = built.tree
            check = validate_evidence(item, raw, tree, attachment_hashes)
        states[item.id.value] = check.state
        if check.state == "stale":
            _add(bag, "stale_source_anchor", "warning", None, item.id.value)
        elif check.state in {"missing", "invalid"}:
            _add(bag, "invalid_evidence", "warning", None, item.id.value)
    return states


def _decision_matches(decision: Decision, record: TypedRecord, evidence_by_id: dict[str, Evidence]) -> bool:
    record_type = record_type_of(record)
    if decision.subject_kind != record_type:
        return False
    record_id = getattr(record, "id", None)
    if record_id is None or decision.subject_id != record_id:
        return False
    if decision.subject_digest != subject_digest(record_type, record):
        return False
    expected: list[EvidenceDigest] = []
    for evidence_id in getattr(record, "evidence_ids", ()):
        item = evidence_by_id.get(evidence_id.value)
        if item is None:
            return False
        expected.append(EvidenceDigest(evidence_id, subject_digest("evidence", item)))
    return tuple(sorted(expected, key=lambda item: item.id)) == decision.evidence_digests


def _claim_binding(claim: Claim, evidence_by_id: dict[str, Evidence]) -> ContentHash | None:
    digests: list[EvidenceDigest] = []
    for evidence_id in claim.evidence_ids:
        item = evidence_by_id.get(evidence_id.value)
        if item is None:
            return None
        digests.append(EvidenceDigest(evidence_id, subject_digest("evidence", item)))
    return claim_binding_digest(subject_digest("claim", claim), tuple(digests))


def _endpoint_exists(
    relation: Relation,
    notes: dict[str, Note],
    claims: dict[str, Claim],
    claim_states: dict[str, str],
) -> bool:
    from knot_base.domain.knowledge import ClaimEndpoint, NoteEndpoint

    if isinstance(relation.source, NoteEndpoint):
        if relation.source.id.value not in notes:
            return False
    else:
        assert isinstance(relation.source, ClaimEndpoint)
        if relation.source.id.value not in claims:
            return False
        if claim_states.get(relation.source.id.value) != "confirmed":
            return False
    if isinstance(relation.target, NoteEndpoint):
        return relation.target.id.value in notes
    assert isinstance(relation.target, ClaimEndpoint)
    return relation.target.id.value in claims and claim_states.get(relation.target.id.value) == "confirmed"


def _overlap(left: TemporalContext, right: TemporalContext) -> bool:
    left_start, left_end = left.validity()
    right_start, right_end = right.validity()
    start = max(left_start, right_start) if left_start and right_start else (left_start or right_start)
    end = min(left_end, right_end) if left_end and right_end else (left_end or right_end)
    if start is not None and end is not None and start >= end:
        return False
    return not (left.software and right.software and (left.software, left.version) != (right.software, right.version))


def _supersession_cycles(relations: tuple[Relation, ...]) -> set[str]:
    edges = [item for item in relations if item.kind == "supersedes" and item.publication.state == "accepted"]
    adjacency: dict[str, set[str]] = {}
    for item in edges:
        source = str(item.source.id)
        target = str(item.target.id)
        adjacency.setdefault(source, set()).add(target)
    bad: set[str] = set()
    for start in adjacency:
        stack: list[tuple[str, tuple[str, ...]]] = [(start, (start,))]
        while stack:
            node, path = stack.pop()
            for nxt in adjacency.get(node, ()):
                if nxt in path:
                    bad.update(path[path.index(nxt) :])
                    bad.add(nxt)
                elif len(path) < 64:
                    stack.append((nxt, (*path, nxt)))
    return bad


def _trail_from_note(
    note: Note,
    document: MarkdownDocument,
    raw: bytes,
    link_context: LinkContext,
    identity_by_path: dict[VaultRelativePath, NoteId],
    evidence_by_id: dict[str, Evidence],
    bag: DiagnosticBag,
) -> KnowledgeTrail | None:
    steps: list[TrailStep] = []
    expected = 1
    identity_pairs = tuple(identity_by_path.items())
    for block in document.blocks:
        if block.kind != "list":
            continue
        text = raw[block.span.start_byte : block.span.end_byte].decode("utf-8", errors="replace")
        for line in text.splitlines():
            if not line.strip():
                continue
            match = _TRAIL_ITEM.match(line)
            if match is None:
                _add(bag, "invalid_evidence", "warning", note.path, "trail_malformed")
                return None
            if int(match.group("number")) != expected:
                _add(bag, "invalid_evidence", "warning", note.path, "trail_numbering")
                return None
            expected += 1
            target = match.group("target").strip()
            resolved = resolve_wikilink(link_context, identity_pairs, note.path, target, block.span)
            if resolved.target_kind != "note" or resolved.target_note_id is None:
                _add(bag, "missing_link_target", "warning", note.path, target)
                return None
            markers = []
            try:
                markers = [EvidenceId.parse(item) for item in _EVIDENCE_MARKER.findall(match.group("markers"))]
            except ValueError:
                _add(bag, "invalid_evidence", "warning", note.path, "trail_evidence")
                return None
            if not markers or any(str(item) not in evidence_by_id for item in markers):
                _add(bag, "invalid_evidence", "warning", note.path, "trail_evidence")
                return None
            steps.append(
                TrailStep(
                    target_note_id=resolved.target_note_id,
                    explanation=match.group("explanation").strip(),
                    evidence_ids=tuple(sorted(markers)),
                )
            )
    if not steps:
        return None
    return KnowledgeTrail(note.id, tuple(steps))


def _manifest_entries(
    inventory: VaultInventory,
    *,
    interchange: bool,
) -> tuple[tuple[str, str, int, int, str], ...]:
    entries = []
    for entry in inventory.entries:
        if entry.kind in {"ignored", "symlink", "special"}:
            continue
        if interchange and entry.kind == "metadata":
            continue
        if entry.kind not in {"note", "attachment", "original", "metadata"}:
            continue
        entries.append(
            (
                entry.path.value,
                entry.kind,
                entry.size,
                entry.link_count,
                entry.content_hash.value if entry.content_hash is not None else "unavailable",
            )
        )
    return tuple(sorted(entries))


def load_knowledge_snapshot(
    inventory: VaultInventory,
    reader: GuardedNoteReader,
    parser: StructuredDocumentParser,
    record_input: RecordInput | None = None,
    *,
    session: PinnedKnowledgeReadSession | None = None,
    rules: InventoryRules | None = None,
    retrieval: bool = False,
) -> Result[KnowledgeSnapshot]:
    """Validate one coherent knowledge snapshot without writing anything."""

    bag = DiagnosticBag()
    record_input = record_input if record_input is not None else RecordInput()
    try:
        notes, note_raw, documents, trees, identity_by_path = _classify_notes(inventory, reader, parser, bag)
    except ValueError as exc:
        if str(exc) == "knowledge_limit":
            return err("INVALID_ARGUMENT")
        raise

    records = _typed_records(inventory, reader, record_input, bag)
    if len(records) > 25_000:
        return err("INVALID_ARGUMENT")
    sources: dict[str, Source] = {}
    evidence_items: list[Evidence] = []
    claims: list[Claim] = []
    relations: list[Relation] = []
    decisions: list[Decision] = []
    transformations: list[TransformationMap] = []
    events: list[ProvenanceEvent] = []
    policies: list[str] = []
    duplicate_ids: set[tuple[str, str]] = set()
    for record, _raw, path in records:
        record_type = record_type_of(record)
        if isinstance(record, Policy):
            identifier = record.key
        elif isinstance(record, Source):
            identifier = str(record.ref.id)
        else:
            identifier = str(record.id)
        key = (record_type, identifier)
        if key in duplicate_ids:
            _add(bag, "knowledge_conflict", "blocking", path, f"{record_type}:{identifier}")
            duplicate_ids.add(key)
        duplicate_ids.add(key)
        if isinstance(record, Source):
            sources[str(record.ref.id)] = record
        elif isinstance(record, Evidence):
            evidence_items.append(record)
        elif isinstance(record, Claim):
            claims.append(record)
        elif isinstance(record, Relation):
            relations.append(record)
        elif isinstance(record, Decision):
            decisions.append(record)
        elif isinstance(record, TransformationMap):
            transformations.append(record)
        elif isinstance(record, ProvenanceEvent):
            events.append(record)
        else:
            policies.append(record.key)

    evidence_by_id = {item.id.value: item for item in evidence_items}
    decision_by_id = {item.id.value: item for item in decisions}
    note_by_id = {item.id.value: item for item in notes}
    evidence_states = _validate_evidence_items(
        tuple(evidence_items),
        sources,
        note_raw,
        trees,
        reader,
        parser,
        inventory,
        bag,
    )

    claim_states: dict[str, str] = {}
    for claim in claims:
        valid = claim.note_id.value in note_by_id and all(
            evidence_states.get(item.value) in {"current", "historical"} for item in claim.evidence_ids
        )
        if not valid:
            claim_states[claim.id.value] = "quarantined"
            _add(bag, "invalid_verification", "warning", None, claim.id.value)
            continue
        if claim.publication.state == "unreviewed":
            claim_states[claim.id.value] = "candidate"
            continue
        if claim.publication.state == "rejected":
            claim_states[claim.id.value] = "history"
            continue
        decision = decision_by_id.get(claim.publication.decision_id.value) if claim.publication.decision_id else None
        if (
            decision is None
            or not _decision_matches(decision, claim, evidence_by_id)
            or decision.outcome != "accepted"
            or claim.origin == "agent_suggestion"
        ):
            claim_states[claim.id.value] = "quarantined"
            _add(bag, "invalid_verification", "warning", None, claim.id.value)
            continue
        claim_states[claim.id.value] = "confirmed"

    relation_states: dict[str, str] = {}
    claims_by_id = {item.id.value: item for item in claims}
    for relation in relations:
        endpoints_ok = _endpoint_exists(relation, note_by_id, claims_by_id, claim_states)
        evidence_ok = bool(relation.evidence_ids) and all(
            evidence_states.get(item.value) in {"current", "historical"} for item in relation.evidence_ids
        )
        supersession_ok = True
        if relation.kind == "supersedes" and relation.status != "rejected" and relation.publication.state != "rejected":
            source_claim = claims_by_id.get(relation.source.id.value)
            target_claim = claims_by_id.get(relation.target.id.value)
            source_observed = source_claim.temporal.observation_key() if source_claim is not None else None
            target_observed = target_claim.temporal.observation_key() if target_claim is not None else None
            supersession_ok = (
                relation.temporal.observed_at is not None
                and source_observed is not None
                and target_observed is not None
                and source_observed > target_observed
            )
        if not endpoints_ok or not evidence_ok or not supersession_ok:
            relation_states[relation.id.value] = "quarantined"
            _add(bag, "invalid_verification", "warning", None, relation.id.value)
            continue
        if relation.status == "rejected" or relation.publication.state == "rejected":
            relation_states[relation.id.value] = "history"
            continue
        if relation.publication.state == "unreviewed":
            if relation.status == "verified":
                relation_states[relation.id.value] = "quarantined"
                _add(bag, "invalid_verification", "warning", None, relation.id.value)
            elif relation.status == "inferred":
                relation_states[relation.id.value] = "candidate"
            else:
                relation_states[relation.id.value] = "candidate"
            continue
        decision = (
            decision_by_id.get(relation.publication.decision_id.value) if relation.publication.decision_id else None
        )
        binding_ok = decision is not None and _decision_matches(decision, relation, evidence_by_id)
        if binding_ok and decision is not None:
            from knot_base.domain.knowledge import ClaimEndpoint

            expected_endpoints: list[ClaimDigest] = []
            for endpoint in (relation.source, relation.target):
                if isinstance(endpoint, ClaimEndpoint):
                    endpoint_claim = next((item for item in claims if item.id == endpoint.id), None)
                    if endpoint_claim is None or claim_states.get(endpoint_claim.id.value) != "confirmed":
                        binding_ok = False
                        continue
                    binding = _claim_binding(endpoint_claim, evidence_by_id)
                    if binding is None:
                        binding_ok = False
                    else:
                        expected_endpoints.append(ClaimDigest(endpoint_claim.id, binding))
            if binding_ok:
                binding_ok = (
                    tuple(sorted(expected_endpoints, key=lambda item: item.id)) == decision.endpoint_claim_digests
                )
        if not binding_ok or relation.status == "inferred" or decision is None or decision.outcome != "accepted":
            relation_states[relation.id.value] = "quarantined"
            _add(bag, "invalid_verification", "warning", None, relation.id.value)
            continue
        relation_states[relation.id.value] = "confirmed"

    superseded = _supersession_cycles(tuple(relations))
    if superseded:
        for relation in relations:
            if relation.kind == "supersedes" and str(relation.source.id) in superseded:
                relation_states[relation.id.value] = "quarantined"
                _add(bag, "invalid_verification", "warning", None, relation.id.value)

    for relation in relations:
        if relation.kind != "contradicts" or relation_states.get(relation.id.value) not in {"confirmed", "candidate"}:
            continue
        if relation.source.kind == "claim" and relation.target.kind == "claim":
            left = claims_by_id.get(relation.source.id.value)
            right = claims_by_id.get(relation.target.id.value)
            if left is not None and right is not None and _overlap(left.temporal, right.temporal):
                _add(bag, "contradictory_claims", "info", None, relation.id.value)

    link_context = build_link_context(
        inventory,
        tuple(sorted((VaultRelativePath(path), document) for path, document in documents.items())),
    )
    link_report = resolve_links(link_context, tuple(sorted(identity_by_path.items())))
    for diagnostic in link_report.diagnostics:
        if diagnostic.code in {"missing_link_target", "missing_attachment"}:
            bag.add(diagnostic)

    trails: list[KnowledgeTrail] = []
    aliases: list[EntityAlias] = []
    for note in notes:
        for alias in note.aliases:
            aliases.append(EntityAlias(note.id, alias))
        if note.kind != "trail":
            continue
        document = documents.get(note.path.value)
        raw = note_raw.get(note.path.value)
        if document is None or raw is None:
            continue
        trail = _trail_from_note(note, document, raw, link_context, identity_by_path, evidence_by_id, bag)
        if trail is not None:
            trails.append(trail)

    referenced = {item.value for claim in claims for item in claim.evidence_ids}
    referenced.update(item.value for relation in relations for item in relation.evidence_ids)
    referenced.update(
        evidence_id.value for trail in trails for step in trail.steps for evidence_id in step.evidence_ids
    )
    for transformation in transformations:
        referenced.update(item.value for item in (*transformation.inputs, *transformation.outputs))
    for event in events:
        referenced.update(item.value for item in event.evidence_ids)
    for item in evidence_items:
        if item.id.value not in referenced:
            _add(bag, "orphan_evidence", "info", None, item.id.value)

    classifications = [Classification("note", note.id.value, "confirmed") for note in notes]
    classifications.extend(
        Classification("claim", claim.id.value, cast("KnowledgeClass", claim_states.get(claim.id.value, "quarantined")))
        for claim in claims
    )
    classifications.extend(
        Classification(
            "relation",
            relation.id.value,
            cast("KnowledgeClass", relation_states.get(relation.id.value, "quarantined")),
        )
        for relation in relations
    )
    classifications.extend(
        Classification(
            "evidence",
            item.id.value,
            "confirmed" if evidence_states.get(item.id.value) in {"current", "historical"} else "quarantined",
        )
        for item in evidence_items
    )
    classifications.extend(Classification("source", str(item.ref.id), "confirmed") for item in sources.values())
    classifications.extend(Classification("decision", item.id.value, "history") for item in decisions)
    classifications.extend(Classification("trail", trail.note_id.value, "confirmed") for trail in trails)

    manifest = _manifest_entries(inventory, interchange=record_input.kind == "interchange")
    digest_payload = bytearray(b"knot-base:knowledge-snapshot:v1\x00")
    for manifest_entry in manifest:
        digest_payload.extend(("|".join(str(value) for value in manifest_entry)).encode("utf-8"))
        digest_payload.extend(b"\x1e")
    for _record, raw, path in sorted(records, key=lambda item: item[2].value):
        digest_payload.extend(path.value.encode("utf-8"))
        digest_payload.extend(b"\x1f")
        digest_payload.extend(hashlib.sha256(raw).hexdigest().encode("ascii"))
        digest_payload.extend(b"\x1e")
    content_digest = ContentHash(hashlib.sha256(digest_payload).hexdigest())

    if session is not None:
        checked = session.validate_root()
        if not isinstance(checked, Ok):
            return err(checked.error.code)
        second = session.scan(rules if rules is not None else InventoryRules(), hash_paths=None)
        if not isinstance(second, Ok):
            return second
        if _manifest_entries(second.value, interchange=record_input.kind == "interchange") != manifest:
            return err("STALE_REVISION")

    retrieval_bytes: tuple[tuple[NoteId, bytes], ...] = ()
    retrieval_trees: tuple[DocumentTree, ...] = ()
    asset_hashes: tuple[tuple[VaultRelativePath, ContentHash], ...] = ()
    evidence_state_pairs: tuple[tuple[str, str], ...] = ()
    source_payloads: tuple[tuple[str, bytes], ...] = ()
    if retrieval:
        retrieval_bytes = tuple(sorted((note.id, note_raw[note.path.value]) for note in notes))
        retrieval_trees = tuple(sorted((trees[note.path.value] for note in notes), key=lambda tree: tree.note_id.value))
        asset_hashes = tuple(
            sorted(
                (entry.path, entry.content_hash)
                for entry in inventory.entries
                if entry.kind in {"attachment", "original"} and entry.content_hash is not None
            )
        )
        evidence_state_pairs = tuple(sorted(evidence_states.items()))
        payloads: list[tuple[str, bytes]] = []
        for source in sources.values():
            if source.ref.size > MAX_SOURCE_BYTES:
                continue
            raw = _source_bytes(source, reader, inventory)
            if raw is not None:
                payloads.append((str(source.ref.id), raw))
        source_payloads = tuple(sorted(payloads))

    return ok(
        KnowledgeSnapshot(
            revision=content_digest,
            content_digest=content_digest,
            notes=notes,
            claims=tuple(claims),
            relations=tuple(relations),
            evidence=tuple(evidence_items),
            decisions=tuple(decisions),
            sources=tuple(sources.values()),
            transformations=tuple(transformations),
            events=tuple(events),
            trails=tuple(trails),
            aliases=tuple(aliases),
            policies=tuple(sorted(policies)),
            classifications=tuple(classifications),
            diagnostics=bag.items(),
            complete=inventory.complete,
            link_context=link_context,
            identity_by_path=tuple(sorted(identity_by_path.items())),
            note_paths=tuple(sorted((note.id, note.path) for note in notes)),
            retrieval_ready=retrieval,
            note_bytes=retrieval_bytes,
            trees=retrieval_trees,
            asset_hashes=asset_hashes,
            evidence_states=evidence_state_pairs,
            source_bytes=source_payloads,
        )
    )


__all__ = [
    "SNAPSHOT_SCHEMA_VERSION",
    "Classification",
    "KnowledgeClass",
    "KnowledgeSnapshot",
    "RecordInput",
    "load_knowledge_snapshot",
]
