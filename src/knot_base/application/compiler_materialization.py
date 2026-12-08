"""Immutable, content-addressed compiler materialization lineage.

A compiler draft may split a rich source into several canonical notes. To make a later
run idempotent without trusting a per-device XDG draft cache, the approved ChangeSet
publishes typed ``.knowledge/`` records: a source anchor, one evidence anchor per logical
output slot, a ``TransformationMap`` and a ``ProvenanceEvent``. Everything is derived from
source/output bytes and canonical UUIDs, so the same materialization yields the same
records and record paths on any device.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from knot_base.application.knowledge_snapshot import KnowledgeSnapshot
from knot_base.domain.compilation import CompilationSnapshot, RenderDraft
from knot_base.domain.identity import ContentHash, NoteId, SourceId, VaultRelativePath
from knot_base.domain.knowledge import (
    EvidenceId,
    ProvenanceEventId,
    TemporalContext,
    TransformationId,
)
from knot_base.domain.knowledge_codec import encode_record
from knot_base.domain.provenance import (
    Evidence,
    NoteAnchor,
    ProvenanceEvent,
    Source,
    SourceAnchor,
    TransformationMap,
    VaultPathOrigin,
    archive_path_for,
)
from knot_base.domain.records import ByteSpan, SourceRef
from knot_base.domain.results import Err, Result, err, ok
from knot_base.domain.sources import source_id_for
from knot_base.domain.tree_builder import build_document_tree
from knot_base.ports import StructuredDocumentParser

_SOURCE_MEDIA_TYPE = "text/markdown"
_OUTPUT_PREFIX = "compiler-output:"
_SYNTHETIC_EVENT_TIME = "1970-01-01T00:00:00Z"


def deterministic_uuid4(material: bytes) -> str:
    raw = bytearray(hashlib.sha256(material).digest()[:16])
    raw[6] = (raw[6] & 0x0F) | 0x40
    raw[8] = (raw[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(raw)))


def source_evidence_id(source_hash: ContentHash) -> EvidenceId:
    return EvidenceId(deterministic_uuid4(b"knot-base:compiler-source-evidence:v1\x00" + source_hash.value.encode()))


def output_evidence_id(note_id: NoteId, content_hash: ContentHash) -> EvidenceId:
    return EvidenceId(
        deterministic_uuid4(
            b"knot-base:compiler-output-evidence:v1\x00"
            + note_id.value.encode()
            + b"\x00"
            + content_hash.value.encode()
        )
    )


def transformation_id(source_hash: ContentHash, output_ids: tuple[EvidenceId, ...]) -> TransformationId:
    ordered = "".join(item.value for item in sorted(output_ids))
    return TransformationId(
        deterministic_uuid4(
            b"knot-base:compiler-transformation:v1\x00" + source_hash.value.encode() + b"\x00" + ordered.encode()
        )
    )


def provenance_event_id(transformation: TransformationId) -> ProvenanceEventId:
    return ProvenanceEventId(
        deterministic_uuid4(b"knot-base:compiler-provenance-event:v1\x00" + transformation.value.encode())
    )


@dataclass(frozen=True, slots=True)
class PriorOutput:
    slot: str
    note_id: NoteId
    content_hash: ContentHash
    path: VaultRelativePath


@dataclass(frozen=True, slots=True)
class MaterializationState:
    by_slot: tuple[PriorOutput, ...] = ()
    ambiguous_slots: tuple[str, ...] = ()

    def output_for(self, slot: str) -> PriorOutput | None:
        return next((item for item in self.by_slot if item.slot == slot), None)

    def note_for(self, slot: str) -> NoteId | None:
        item = self.output_for(slot)
        return item.note_id if item is not None else None


def prior_materialization(
    knowledge: KnowledgeSnapshot,
    source_note_id: NoteId,
) -> MaterializationState:
    """Return slots that provably map to one live, hash-matching output note."""

    evidence_by_id = {item.id.value: item for item in knowledge.evidence}
    evidence_states = dict(knowledge.evidence_states)
    raw_by_note = dict(knowledge.note_bytes)
    path_by_note = dict(knowledge.note_paths)
    candidates: dict[str, list[PriorOutput]] = {}
    for transformation in knowledge.transformations:
        if transformation.operation not in {"split", "rewrite"} or len(transformation.inputs) != 1:
            continue
        left = evidence_by_id.get(transformation.inputs[0].value)
        if not isinstance(left, Evidence) or not isinstance(left.anchor, SourceAnchor):
            continue
        if evidence_states.get(left.id.value) != "current":
            continue
        if not any(
            event.transformation_id == transformation.id
            and event.subject_kind == "note"
            and event.subject_id == source_note_id
            for event in knowledge.events
        ):
            continue
        valid = True
        staged: list[PriorOutput] = []
        for output_id in transformation.outputs:
            output = evidence_by_id.get(output_id.value)
            if not isinstance(output, Evidence) or not isinstance(output.anchor, NoteAnchor):
                valid = False
                break
            if not output.attribution.startswith(_OUTPUT_PREFIX):
                valid = False
                break
            slot = output.attribution[len(_OUTPUT_PREFIX) :]
            note_id = output.anchor.note_id
            current = raw_by_note.get(note_id)
            path = path_by_note.get(note_id)
            if not slot or current is None or path is None:
                valid = False
                break
            if ContentHash.of_bytes(current) != output.anchor.snapshot_hash:
                valid = False
                break
            staged.append(
                PriorOutput(
                    slot=slot,
                    note_id=note_id,
                    content_hash=output.anchor.snapshot_hash,
                    path=path,
                )
            )
        if not valid:
            continue
        for item in staged:
            candidates.setdefault(item.slot, []).append(item)
    unique: list[PriorOutput] = []
    ambiguous: list[str] = []
    for slot, items in sorted(candidates.items()):
        distinct = {(item.note_id, item.content_hash) for item in items}
        if len(distinct) == 1:
            unique.append(items[0])
        else:
            ambiguous.append(slot)
    return MaterializationState(by_slot=tuple(unique), ambiguous_slots=tuple(ambiguous))


def _record_path(kind: str, identifier: str) -> VaultRelativePath:
    # Canonical codec paths: ``.knowledge/<record directory>/<id>.json``.
    return VaultRelativePath(f".knowledge/{kind}/{identifier}.json")


def _output_evidence(
    snapshot: CompilationSnapshot,
    output_raw: bytes,
    note_id: NoteId,
    slot: str,
    parser: StructuredDocumentParser,
) -> Result[tuple[Evidence, VaultRelativePath]]:
    content_hash = ContentHash.of_bytes(output_raw)
    parsed = parser.parse_document(VaultRelativePath(f"compiler/{note_id}.md"), output_raw)
    if isinstance(parsed, Err):
        return parsed
    built = build_document_tree(parsed.value, output_raw, note_id)
    tree = built.tree
    if tree is None:
        return err("UNAVAILABLE")
    root = next((node for node in tree.nodes if node.node_id == tree.root_id), None)
    if root is None:
        return err("UNAVAILABLE")
    evidence = Evidence(
        id=output_evidence_id(note_id, content_hash),
        anchor=NoteAnchor(
            note_id=note_id,
            node_id=tree.root_id,
            snapshot_hash=content_hash,
            span=root.span,
            tree_schema_version=tree.schema_version,
            parser_version=tree.parser_version,
            binding="current",
        ),
        excerpt_hash=content_hash,
        attribution=f"{_OUTPUT_PREFIX}{slot}",
        temporal=TemporalContext(),
    )
    return ok((evidence, _record_path("evidence", evidence.id.value)))


def build_materialization_records(
    snapshot: CompilationSnapshot,
    render: RenderDraft,
    parser: StructuredDocumentParser,
) -> Result[tuple[tuple[VaultRelativePath, bytes], ...]]:
    """Build typed lineage records for outputs whose record path is not yet canonical."""

    if snapshot.note_id is None or snapshot.path is None:
        return ok(())
    source_hash = snapshot.raw_hash
    source_id = source_id_for(source_hash, _SOURCE_MEDIA_TYPE)
    existing = {path.value for path in snapshot.inventory_paths}
    records: list[tuple[VaultRelativePath, bytes]] = []

    source_record = Source(
        ref=SourceRef(source_id, source_hash, _SOURCE_MEDIA_TYPE, len(snapshot.raw)),
        origin=VaultPathOrigin("vault_path", snapshot.path),
        archive_path=archive_path_for(source_hash),
        attribution="knot-base compiler source",
    )
    source_path = _record_path("sources", str(source_id))
    if source_path.value not in existing:
        records.append((source_path, encode_record(source_record).encode()))

    input_evidence = Evidence(
        id=source_evidence_id(source_hash),
        anchor=SourceAnchor(
            source_id=SourceId(str(source_id)),
            snapshot_hash=source_hash,
            byte_span=ByteSpan(0, len(snapshot.raw)),
        ),
        excerpt_hash=source_hash,
        attribution="compiler-source",
        temporal=TemporalContext(),
    )
    input_path = _record_path("evidence", input_evidence.id.value)
    if input_path.value not in existing:
        records.append((input_path, encode_record(input_evidence).encode()))

    output_evidence: list[Evidence] = []
    for output in render.outputs:
        if output.slot is None or output.slot == "archive":
            continue
        built = _output_evidence(snapshot, output.raw, output.note_id, output.slot, parser)
        if isinstance(built, Err):
            return built
        evidence, path = built.value
        output_evidence.append(evidence)
        if path.value not in existing:
            records.append((path, encode_record(evidence).encode()))
    if not output_evidence:
        return ok(tuple(sorted(records, key=lambda item: item[0].value)))

    output_ids = tuple(sorted(item.id for item in output_evidence))
    transformation = TransformationMap(
        id=transformation_id(source_hash, output_ids),
        inputs=(input_evidence.id,),
        outputs=output_ids,
        operation="split" if len(output_ids) > 1 else "rewrite",
    )
    transformation_path = _record_path("transformations", transformation.id.value)
    if transformation_path.value not in existing:
        records.append((transformation_path, encode_record(transformation).encode()))
        event = ProvenanceEvent(
            id=provenance_event_id(transformation.id),
            event_kind="transformed",
            subject_kind="note",
            subject_id=snapshot.note_id,
            occurred_at=_SYNTHETIC_EVENT_TIME,
            evidence_ids=tuple(sorted((input_evidence.id, *(item.id for item in output_evidence)))),
            transformation_id=transformation.id,
            decision_id=None,
        )
        event_path = _record_path("events", event.id.value)
        if event_path.value not in existing:
            records.append((event_path, encode_record(event).encode()))
    return ok(tuple(sorted(records, key=lambda item: item[0].value)))


__all__ = [
    "MaterializationState",
    "PriorOutput",
    "build_materialization_records",
    "deterministic_uuid4",
    "output_evidence_id",
    "prior_materialization",
    "provenance_event_id",
    "source_evidence_id",
    "transformation_id",
]
