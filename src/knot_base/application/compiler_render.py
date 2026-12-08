"""Byte-slice rendering of a compilation draft.

Copied source slices stay exact; generated framing is separated into its own pieces so
lineage can prove what was retained, relocated, quoted or synthesized. No provider text
is accepted as Markdown here: only typed decisions and frozen source bytes are rendered.
"""

from __future__ import annotations

import json
import re
import unicodedata

from knot_base.application.retrieval_snapshot import RetrievalSnapshot
from knot_base.domain.compilation import (
    CompilationSnapshot,
    ExistingArticle,
    LinkMigration,
    OutputNote,
    OutputPiece,
    RenderDraft,
    StagedSource,
    TopicDecision,
)
from knot_base.domain.identity import ContentHash, NoteId, VaultRelativePath
from knot_base.domain.results import Err, Result, err, ok

_SLUG = re.compile(r"[^a-z0-9]+")
_MAX_PATH_PART = 64


class _OutputBuilder:
    def __init__(
        self,
        note_id: NoteId,
        path: VaultRelativePath,
        role: str,
        *,
        created: bool,
        source_note_id: NoteId | None,
        slot: str | None = None,
    ) -> None:
        self.note_id = note_id
        self.path = path
        self.role = role
        self.created = created
        self.source_note_id = source_note_id
        self.slot = slot
        self._chunks: list[bytes] = []
        self._pieces: list[OutputPiece] = []
        self._offset = 0

    def copy(self, content: bytes, ordinal: int, element_hash: ContentHash) -> None:
        if not content:
            return
        start = self._offset
        self._chunks.append(content)
        self._offset += len(content)
        self._pieces.append(
            OutputPiece(
                origin_ordinals=(ordinal,),
                start_byte=start,
                end_byte=self._offset,
                kind="copy",
                element_hash=element_hash,
            )
        )

    def generated(self, content: bytes) -> None:
        if not content:
            return
        start = self._offset
        self._chunks.append(content)
        self._offset += len(content)
        self._pieces.append(OutputPiece(origin_ordinals=(), start_byte=start, end_byte=self._offset, kind="generated"))

    def prefix(self, content: bytes) -> None:
        """Append an unchanged existing-note prefix without claiming source lineage."""

        self.generated(content)

    def raw(self) -> bytes:
        return b"".join(self._chunks)

    def build(self) -> OutputNote:
        return OutputNote(
            note_id=self.note_id,
            path=self.path,
            role=self.role,  # type: ignore[arg-type]
            raw=self.raw(),
            created=self.created,
            source_note_id=self.source_note_id,
            pieces=tuple(self._pieces),
            slot=self.slot,
        )


def _normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _slug(value: str) -> str:
    collapsed = _SLUG.sub("-", _normalize(value)).strip("-")
    return (collapsed[:_MAX_PATH_PART] or "section").strip("-")


def _safe_title(value: str) -> str:
    value = re.sub(r"\]\]", "]", value)
    value = re.sub(r"\|", "/", value)
    return " ".join(value.split())[:200]


def _frontmatter(note_id: NoteId, role: str, title: str, source_ref: str) -> bytes:
    header = (
        "---\n"
        f"id: {note_id}\n"
        "kb_schema: 2\n"
        f"type: {role}\n"
        f"title: {json.dumps(_safe_title(title), ensure_ascii=False)}\n"
        "aliases: []\n"
        f"source: {json.dumps(source_ref, ensure_ascii=False)}\n"
        "---\n\n"
    )
    return header.encode("utf-8")


def _new_path(
    snapshot: CompilationSnapshot,
    title: str,
    role: str,
    note_id: NoteId,
    reserved: set[str],
) -> Result[VaultRelativePath]:
    directory = snapshot.path.parts[:-1] if snapshot.path is not None else ("imports",)
    name = f"{_slug(title)}--{str(note_id)[:8]}.md"
    candidate = VaultRelativePath("/".join((*directory, name)))
    if candidate.value.casefold() in reserved:
        return err("DESTINATION_CONFLICT")
    return ok(candidate)


def _blocks(snapshot: CompilationSnapshot) -> tuple[tuple[object, int], ...]:
    offset = 1 if snapshot.document.frontmatter.span is not None else 0
    return tuple((block, block.ordinal + offset) for block in snapshot.document.blocks)


def _section_elements(
    snapshot: CompilationSnapshot, ordinals: tuple[int, ...]
) -> tuple[tuple[bytes, int, ContentHash], ...]:
    values: list[tuple[bytes, int, ContentHash]] = []
    for ordinal in sorted(ordinals):
        element = snapshot.element(ordinal)
        values.append((snapshot.slice(element), ordinal, element.element_hash))
    return tuple(values)


def _source_kind(snapshot: CompilationSnapshot) -> str:
    if isinstance(snapshot.input, StagedSource):
        source_id = str(snapshot.input.source_id)
        return source_id.rsplit("-", 1)[-1]
    return "md"


def _literal_fence(raw: bytes) -> bytes:
    longest = 0
    current = 0
    for byte in raw:
        if byte == 96:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return b"`" * max(3, longest + 1)


def _append_staged_body(builder: _OutputBuilder, snapshot: CompilationSnapshot) -> None:
    raw = snapshot.raw
    if _source_kind(snapshot) == "txt":
        fence = _literal_fence(raw)
        builder.generated(fence + b"\n")
        element = snapshot.top_level()[0] if snapshot.top_level() else None
        if element is not None:
            builder.copy(snapshot.slice(element), element.ordinal, element.element_hash)
        if not raw.endswith(b"\n"):
            builder.generated(b"\n")
        builder.generated(fence + b"\n")
        return
    frontmatter = snapshot.document.frontmatter
    span = frontmatter.span
    if span is not None:
        builder.generated(b"<!-- original frontmatter\n")
        element = next(item for item in snapshot.top_level() if item.kind == "frontmatter")
        builder.copy(snapshot.slice(element), element.ordinal, element.element_hash)
        if not raw[span.start_byte : span.end_byte].endswith(b"\n"):
            builder.generated(b"\n")
        builder.generated(b"-->\n\n")
    for _block, ordinal in _blocks(snapshot):
        element = snapshot.element(ordinal)
        builder.copy(snapshot.slice(element), ordinal, element.element_hash)


def _archive_self_link(snapshot: CompilationSnapshot) -> bool:
    path = snapshot.path
    if path is None:
        return False
    stem = path.parts[-1].rsplit(".", 1)[0]
    for ref in snapshot.document.inline_refs:
        target = ref.wikilink.path_part if ref.wikilink is not None else None
        if target is None:
            continue
        name = target.rsplit("/", 1)[-1].rsplit("#", 1)[0]
        if name in {path.value, stem, f"{stem}.md"}:
            return True
    return False


def _inbound_sites(snapshot: CompilationSnapshot, view: RetrievalSnapshot | None) -> tuple[str, ...]:
    """Return notes whose prose links to the archived path, ignoring fenced code.

    v1-05 does not rewrite unrelated inbound notes; it records each affected site as a
    pending migration so review cannot silently assume the old address still resolves.
    """

    path = snapshot.path
    if path is None or view is None:
        return ()
    old_path = path.value
    stem = path.parts[-1].rsplit(".", 1)[0]
    names = {old_path, stem, f"{stem}.md"}
    sites: list[str] = []
    for note_id, raw in view.note_bytes:
        if note_id == snapshot.note_id:
            continue
        in_fence = False
        for line in raw.decode("utf-8", errors="replace").splitlines():
            stripped = line.lstrip()
            if stripped.startswith(("```", "~~~")):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for target in re.findall(r"\[\[([^\]\n]+)\]\]", line):
                link = target.split("|", 1)[0].split("#", 1)[0].strip()
                if link in names or link.rsplit("/", 1)[-1] in names:
                    sites.append(str(note_id))
                    break
        if len(sites) >= 256:
            break
    return tuple(sorted(set(sites)))


def _target_meta(snapshot: CompilationSnapshot, note_id: NoteId) -> tuple[VaultRelativePath, str] | None:
    for candidate_id, path, title, _aliases, _hash in snapshot.known_notes:
        if candidate_id == note_id:
            return path, title
    return None


def _target_hash(snapshot: CompilationSnapshot, note_id: NoteId) -> ContentHash | None:
    for candidate_id, _path, _title, _aliases, raw_hash in snapshot.known_notes:
        if candidate_id == note_id:
            return raw_hash
    return None


def _decision_title(snapshot: CompilationSnapshot, decision: TopicDecision) -> str:
    for ordinal in sorted(decision.source_ordinals):
        element = snapshot.element(ordinal)
        if element.kind == "heading":
            return snapshot.slice(element).decode("utf-8", errors="replace").strip().lstrip("#").strip()
    return decision.subject_key or "Section"


def render_draft(
    snapshot: CompilationSnapshot,
    decisions: tuple[TopicDecision, ...],
    allocations: dict[str, NoteId],
    *,
    view: RetrievalSnapshot | None = None,
) -> Result[RenderDraft]:
    if snapshot.note_id is not None and snapshot.path is None:
        return err("INVALID_ARGUMENT")
    created = [decision for decision in decisions if decision.action == "CREATE" and decision.status == "proposed"]
    created_ordinals: dict[int, TopicDecision] = {}
    for decision in created:
        for ordinal in decision.source_ordinals:
            if ordinal in created_ordinals:
                return err("INVALID_ARGUMENT")
            created_ordinals[ordinal] = decision
    link_after: dict[int, TopicDecision] = {}
    for decision in decisions:
        if decision.action == "LINK" and decision.status == "proposed":
            link_after[max(decision.source_ordinals)] = decision
    enrich = [
        decision
        for decision in decisions
        if decision.action == "ENRICH" and decision.status == "proposed" and decision.target_note_id is not None
    ]
    archive_mode = isinstance(snapshot.input, ExistingArticle) and snapshot.input.identity_mode == "archive"
    reserved = {path.value.casefold() for path in snapshot.inventory_paths}
    if snapshot.path is not None:
        reserved.add(snapshot.path.value.casefold())
    diagnostics: list[str] = []
    blocked = False
    if archive_mode and _archive_self_link(snapshot):
        blocked = True
        diagnostics.append("ARCHIVE_SELF_LINK_BLOCKED")

    if snapshot.note_id is not None and not archive_mode:
        overview_id = snapshot.note_id
        assert snapshot.path is not None
        overview_path = snapshot.path
        overview = _OutputBuilder(
            overview_id,
            overview_path,
            "overview",
            created=False,
            source_note_id=overview_id,
            slot="overview",
        )
        frontmatter_span = snapshot.document.frontmatter.span
        if frontmatter_span is not None:
            element = next(item for item in snapshot.top_level() if item.kind == "frontmatter")
            overview.copy(snapshot.slice(element), element.ordinal, element.element_hash)
        for _block, ordinal in _blocks(snapshot):
            element = snapshot.element(ordinal)
            if ordinal in created_ordinals:
                decision = created_ordinals[ordinal]
                if ordinal == min(decision.source_ordinals):
                    new_id = allocations.get(decision.target_slot or "")
                    if new_id is None:
                        return err("INTERNAL")
                    created_note = _build_created_note(snapshot, decision, new_id, reserved)
                    if isinstance(created_note, Err):
                        return created_note
                    _note, path = created_note.value
                    label = _safe_title(_decision_title(snapshot, decision))
                    overview.generated(f"> Moved to [[{path.value}|{label}]]\n\n".encode())
                continue
            overview.copy(snapshot.slice(element), ordinal, element.element_hash)
            linked = link_after.get(ordinal)
            if linked is not None and linked.target_note_id is not None:
                meta = _target_meta(snapshot, linked.target_note_id)
                if meta is None:
                    diagnostics.append("LINK_TARGET_UNRESOLVED")
                else:
                    overview.generated(f"\n> Related: [[{meta[0].value}|{_safe_title(meta[1])}]]\n\n".encode())
        outputs: list[OutputNote] = [overview.build()]
    else:
        fresh_overview_id = allocations.get("overview")
        if fresh_overview_id is None:
            return err("INTERNAL")
        role = "overview"
        title = snapshot.title
        path_result = _new_path(snapshot, title, role, fresh_overview_id, reserved)
        if isinstance(path_result, Err):
            return path_result
        overview_path = path_result.value
        reserved.add(overview_path.value.casefold())
        overview = _OutputBuilder(
            fresh_overview_id,
            overview_path,
            role,
            created=True,
            source_note_id=None,
            slot="overview",
        )
        overview.generated(_frontmatter(fresh_overview_id, role, title, snapshot.subject_ref))
        if isinstance(snapshot.input, StagedSource):
            _append_staged_body(overview, snapshot)
        else:
            for _block, ordinal in _blocks(snapshot):
                element = snapshot.element(ordinal)
                if ordinal in created_ordinals:
                    decision = created_ordinals[ordinal]
                    if ordinal == min(decision.source_ordinals):
                        new_id = allocations.get(decision.target_slot or "")
                        if new_id is None:
                            return err("INTERNAL")
                        created_note = _build_created_note(snapshot, decision, new_id, reserved)
                        if isinstance(created_note, Err):
                            return created_note
                        _note, path = created_note.value
                        label = _safe_title(_decision_title(snapshot, decision))
                        overview.generated(f"> Moved to [[{path.value}|{label}]]\n\n".encode())
                    continue
                overview.copy(snapshot.slice(element), ordinal, element.element_hash)
        outputs = [overview.build()]

    for decision in created:
        created_id = allocations.get(decision.target_slot or "")
        if created_id is None:
            return err("INTERNAL")
        if any(output.note_id == created_id for output in outputs):
            continue
        built = _build_created_note(snapshot, decision, created_id, reserved)
        if isinstance(built, Err):
            return built
        note, path = built.value
        reserved.add(path.value.casefold())
        outputs.append(note)

    for decision in enrich:
        target_id = decision.target_note_id
        if target_id is None or target_id == snapshot.note_id:
            continue
        meta = _target_meta(snapshot, target_id)
        if meta is None or view is None:
            diagnostics.append("ENRICH_TARGET_UNRESOLVED")
            continue
        if any(output.note_id == target_id for output in outputs):
            continue
        raw = view.raw(target_id)
        if raw is None:
            diagnostics.append("ENRICH_TARGET_UNRESOLVED")
            continue
        builder = _OutputBuilder(
            target_id,
            meta[0],
            "concept",
            created=False,
            source_note_id=target_id,
            slot=None,
        )
        marker_label = f"<!-- enriched from {snapshot.subject_ref} -->".encode()
        marker = f"\n\n{marker_label.decode()}\n\n".encode()
        if marker_label in raw:
            # Idempotent repeat: the target already carries enrichment from this subject.
            continue
        builder.prefix(raw)
        builder.generated(marker)
        for content, ordinal, element_hash in _section_elements(snapshot, decision.source_ordinals):
            builder.copy(content, ordinal, element_hash)
        outputs.append(builder.build())

    migrations: list[LinkMigration] = []
    if archive_mode:
        old_id = snapshot.note_id
        old_path = snapshot.path
        if old_id is None or old_path is None:
            return err("INTERNAL")
        sites = _inbound_sites(snapshot, view) or ("vault",)
        for site in sites:
            migrations.append(
                LinkMigration(
                    old_note_id=old_id,
                    old_path=old_path,
                    old_anchor=None,
                    new_note_id=outputs[0].note_id,
                    new_path=overview_path,
                    new_anchor=None,
                    inbound_site=f"note:{site}" if site != "vault" else "vault",
                    status="pending",
                )
            )
        diagnostics.append("INBOUND_LINK_MIGRATION_PENDING")
    for decision in decisions:
        if decision.action != "LINK" or decision.target_note_id is None:
            continue
        meta = _target_meta(snapshot, decision.target_note_id)
        if meta is None or snapshot.note_id is None or snapshot.path is None:
            continue
        migrations.append(
            LinkMigration(
                old_note_id=snapshot.note_id,
                old_path=snapshot.path,
                old_anchor=None,
                new_note_id=decision.target_note_id,
                new_path=meta[0],
                new_anchor=None,
                inbound_site="overview_section",
                status="resolved",
            )
        )

    if len(outputs) > 32:
        return err("INVALID_ARGUMENT")
    archive_note = None
    if archive_mode:
        old_id = snapshot.note_id
        old_path = snapshot.path
        if old_id is None or old_path is None:
            return err("INTERNAL")
        archive_path = _archive_path(snapshot, old_id)
        builder = _OutputBuilder(old_id, archive_path, "overview", created=False, source_note_id=old_id, slot="archive")
        for element in snapshot.top_level():
            builder.copy(snapshot.slice(element), element.ordinal, element.element_hash)
        archive_note = builder.build()
        if archive_path.value.casefold() in reserved:
            return err("DESTINATION_CONFLICT")
    no_change = False
    if not archive_mode and snapshot.note_id is not None and snapshot.raw == outputs[0].raw:
        no_change = len(outputs) == 1
    return ok(
        RenderDraft(
            snapshot_key=snapshot.key,
            outputs=tuple(outputs),
            assets=snapshot.assets,
            link_migrations=tuple(migrations),
            diagnostics=tuple(sorted(set(diagnostics))),
            no_change=no_change,
            blocked=blocked,
            archive=archive_note,
        )
    )


def _archive_path(snapshot: CompilationSnapshot, note_id: NoteId) -> VaultRelativePath:
    assert snapshot.path is not None
    directory = snapshot.path.parts[:-1]
    stem = snapshot.path.parts[-1].rsplit(".", 1)[0]
    candidate = VaultRelativePath("/".join((*directory, f"{stem}--original-{str(note_id)[:8]}.md")))
    return candidate


def _build_created_note(
    snapshot: CompilationSnapshot,
    decision: TopicDecision,
    note_id: NoteId,
    reserved: set[str],
) -> Result[tuple[OutputNote, VaultRelativePath]]:
    heading = ""
    for ordinal in sorted(decision.source_ordinals):
        element = snapshot.element(ordinal)
        if element.kind == "heading":
            text = snapshot.slice(element).decode("utf-8", errors="replace").strip()
            heading = text.lstrip("#").strip()
            break
    title = heading or decision.subject_key or "Section"
    role = decision.target_slot.split("-", 1)[0] if decision.target_slot else "concept"
    if role not in {"overview", "concept", "method", "reference"}:
        role = "concept"
    path_result = _new_path(snapshot, title, role, note_id, reserved)
    if isinstance(path_result, Err):
        return path_result
    path = path_result.value
    builder = _OutputBuilder(note_id, path, role, created=True, source_note_id=None, slot=decision.target_slot)
    builder.generated(_frontmatter(note_id, role, title, snapshot.subject_ref))
    for content, ordinal, element_hash in _section_elements(snapshot, decision.source_ordinals):
        builder.copy(content, ordinal, element_hash)
        if not content.endswith(b"\n"):
            builder.generated(b"\n")
    return ok((builder.build(), path))
