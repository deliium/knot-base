from __future__ import annotations

import hashlib
from pathlib import Path

from knot_base.adapters.knowledge_graph import InMemoryKnowledgeGraph
from knot_base.adapters.knowledge_reader import KnowledgeReadSession
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.retrieval_fts import FtsRetrievalIndex
from knot_base.application.knowledge_snapshot import load_knowledge_snapshot
from knot_base.application.retrieval_snapshot import RetrievalSnapshot, build_retrieval_snapshot
from knot_base.domain.identity import Revision, VaultFingerprint
from knot_base.domain.results import Ok
from knot_base.domain.vault import InventoryRules

FIXTURES = Path(__file__).parent / "fixtures"


def knowledge_view(vault: Path) -> RetrievalSnapshot:
    root = vault.resolve()
    session = KnowledgeReadSession(root)
    opened = session.open()
    assert isinstance(opened, Ok), opened
    try:
        rules = InventoryRules()
        scanned = session.scan(rules)
        assert isinstance(scanned, Ok), scanned
        snapshot = load_knowledge_snapshot(
            scanned.value,
            session,
            ObsidianMarkdownParser(),
            session=session,
            rules=rules,
            retrieval=True,
        )
        assert isinstance(snapshot, Ok), snapshot
        view = build_retrieval_snapshot(snapshot.value)
        assert isinstance(view, Ok), view
        return view.value
    finally:
        session.close()


def retrieval_index(tmp_path: Path, view: RetrievalSnapshot) -> FtsRetrievalIndex:
    index = FtsRetrievalIndex(tmp_path, VaultFingerprint.for_root(Path("/fixture")))
    built = index.build(
        revision=view.revision,
        generation=view.generation,
        units=view.units,
        coverage=view.coverage,
        tags_by_note={meta.note_id: meta.tags for meta in view.notes},
    )
    assert isinstance(built, Ok), built
    return index


def graph_for(view: RetrievalSnapshot) -> InMemoryKnowledgeGraph:
    knowledge = view.knowledge
    return InMemoryKnowledgeGraph(
        Revision(knowledge.revision.value),
        knowledge.confirmed_relations(),
        claims=knowledge.claims,
        complete=knowledge.complete,
    )


def write_note(root: Path, name: str, note_id: str, body: str, *, title: str = "Note") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (f"---\nid: {note_id}\nkb_schema: 2\ntype: concept\ntitle: {title}\n---\n\n# {title}\n\n{body}\n").encode()
    path.write_bytes(raw)


def hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def unit_for(view: RetrievalSnapshot, note_id: str, needle: str) -> tuple[int, int]:
    raw = next(raw for item_id, raw in view.note_bytes if item_id.value == note_id)
    index = raw.find(needle.encode("utf-8"))
    assert index >= 0
    return index, index + len(needle.encode("utf-8"))


__all__ = [
    "FIXTURES",
    "graph_for",
    "hashes",
    "knowledge_view",
    "retrieval_index",
    "unit_for",
    "write_note",
]
