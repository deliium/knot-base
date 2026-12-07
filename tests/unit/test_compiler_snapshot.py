from __future__ import annotations

from itertools import pairwise
from pathlib import Path

from tests.compiler_support import (
    ATLAS_ID,
    COMPILER_VAULT,
    GIT_HEAD,
    NoSources,
    checkout,
    snapshot_for,
    view_for,
)

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader
from knot_base.adapters.importers import default_registry
from knot_base.adapters.knowledge_reader import KnowledgeReadSession
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.adapters.source_store import LocalSourceReader, LocalSourceStore
from knot_base.application.compiler_snapshot import freeze_inputs
from knot_base.domain.compilation import CompilationLimits, ExistingArticle, SnapshotKey, StagedSource
from knot_base.domain.identity import ContentHash, SourceId
from knot_base.domain.results import Err, Ok


def test_existing_article_freezes_exact_partition_and_assets() -> None:
    view = view_for()
    parser = ObsidianMarkdownParser()
    session = KnowledgeReadSession(COMPILER_VAULT.resolve())
    assert isinstance(session.open(), Ok)
    try:
        frozen = freeze_inputs(
            ExistingArticle(ATLAS_ID),
            view,
            parser,
            session,
            NoSources(),
            default_registry(parser),
            git_head=GIT_HEAD,
            checkout_binding=checkout(),
            policy_digest=ContentHash.of_bytes(b"policy"),
        )
        assert isinstance(frozen, Ok), frozen
        snapshot = frozen.value
        top = snapshot.top_level()
        assert top[0].span.start_byte == 0
        assert top[-1].span.end_byte == len(snapshot.raw)
        for left, right in pairwise(top):
            assert left.span.end_byte == right.span.start_byte
        assert snapshot.raw_hash == ContentHash.of_bytes(snapshot.raw)
        assert snapshot.known_notes
        assert any(asset.path.value.endswith("diagram.png") for asset in snapshot.assets)
        assert isinstance(snapshot.key, SnapshotKey)
        assert snapshot.raw.decode("utf-8")
    finally:
        session.close()


def test_snapshot_key_is_stable_for_identical_input() -> None:
    first = snapshot_for()
    second = snapshot_for()
    assert first.key == second.key
    assert first.raw == second.raw


def test_caps_fail_closed_before_expensive_work() -> None:
    view = view_for()
    parser = ObsidianMarkdownParser()
    session = KnowledgeReadSession(COMPILER_VAULT.resolve())
    assert isinstance(session.open(), Ok)
    try:
        frozen = freeze_inputs(
            ExistingArticle(ATLAS_ID),
            view,
            parser,
            session,
            NoSources(),
            default_registry(parser),
            git_head=GIT_HEAD,
            checkout_binding=checkout(),
            policy_digest=ContentHash.of_bytes(b"policy"),
            limits=CompilationLimits(max_subject_bytes=10),
        )
        assert isinstance(frozen, Err)
        assert frozen.error.code == "INVALID_ARGUMENT"
    finally:
        session.close()


def test_staged_markdown_reads_exact_bytes_and_coverage(tmp_path: Path) -> None:
    store = DerivedStore(tmp_path / "data")
    sources = LocalSourceStore(store)
    raw = b"---\ntitle: Imported\n---\n\n# Imported\n\nSee [[assets/diagram.png]].\n"
    staged = sources.stage_local(raw, "text/markdown")
    assert isinstance(staged, Ok)
    view = view_for()
    parser = ObsidianMarkdownParser()
    session = KnowledgeReadSession(COMPILER_VAULT.resolve())
    assert isinstance(session.open(), Ok)
    try:
        frozen = freeze_inputs(
            StagedSource(SourceId(str(staged.value.id))),
            view,
            parser,
            session,
            sources,
            default_registry(parser),
            git_head=GIT_HEAD,
            checkout_binding=checkout(),
            policy_digest=ContentHash.of_bytes(b"policy"),
        )
        assert isinstance(frozen, Ok), frozen
        snapshot = frozen.value
        assert snapshot.raw == raw
        assert snapshot.raw_hash == staged.value.content_hash
        assert snapshot.import_coverage is not None
        assert snapshot.import_coverage.input_bytes == len(raw)
        assert snapshot.note_id is None and snapshot.source_id == staged.value.id
    finally:
        session.close()


def test_read_only_source_reader_does_not_create_root(tmp_path: Path) -> None:
    root = tmp_path / "absent"
    reader = DerivedStoreReader(root)
    source_reader = LocalSourceReader(reader)
    result = source_reader.read_by_id(SourceId(f"src-{'0' * 64}-md"), 1024)
    assert isinstance(result, Err)
    assert not root.exists()
