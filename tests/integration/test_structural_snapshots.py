from __future__ import annotations

import json
import os
from pathlib import Path

from knot_base.adapters.derived_store import DerivedStore
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.structural_store import FileStructuralIndex, revision_for
from knot_base.domain.identity import NoteId, VaultFingerprint, VaultRelativePath
from knot_base.domain.indexes import IndexFingerprint
from knot_base.domain.manifest import artifact_to_payload, build_artifact, locators_from_tree
from knot_base.domain.results import Ok
from knot_base.domain.tree_builder import build_document_tree

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "vault" / "Atlas.md"
GOLDEN = ROOT / "tests" / "fixtures" / "expected" / "atlas.manifest.json"


def atlas_artifact():
    raw = FIXTURE.read_bytes()
    document = ObsidianMarkdownParser().parse_document(VaultRelativePath("Atlas.md"), raw)
    assert isinstance(document, Ok)
    note_id = NoteId(document.value.frontmatter.id_value or "")
    tree = build_document_tree(document.value, raw, note_id).tree
    assert tree is not None
    artifact = build_artifact(
        VaultRelativePath("Atlas.md"),
        document.value,
        tree,
        locators_from_tree(tree, document.value),
        document.value.diagnostics,
    )
    return raw, document.value, artifact


def test_atlas_manifest_matches_golden_snapshot() -> None:
    _raw, _document, artifact = atlas_artifact()
    payload = artifact_to_payload(artifact)
    text = json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(text, encoding="utf-8")
    assert GOLDEN.exists(), "run with UPDATE_GOLDEN=1 to create the golden artifact"
    assert GOLDEN.read_text(encoding="utf-8") == text


def test_structural_index_round_trips_through_xdg_store(tmp_path: Path) -> None:
    _raw, document, artifact = atlas_artifact()
    store = DerivedStore(tmp_path / "cache")
    index = FileStructuralIndex(store, VaultFingerprint("a" * 64), document.parser_version)
    fingerprint = IndexFingerprint(
        schema_version=1,
        index_kind="structural",
        index_version="structural-v1",
        parser_version=document.parser_version,
        note_id=artifact.tree.note_id,
        note_content_hash=document.raw_hash,
        asset_hashes=(),
    )
    assert isinstance(index.store(artifact.tree, fingerprint), Ok)
    revision = revision_for(fingerprint)
    loaded = index.load(artifact.tree.note_id, revision)
    assert isinstance(loaded, Ok)
    assert loaded.value == artifact.tree
    restored_fingerprint = index.fingerprint(artifact.tree.note_id, revision)
    assert isinstance(restored_fingerprint, Ok)
    assert restored_fingerprint.value == fingerprint
