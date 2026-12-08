from __future__ import annotations

from pathlib import Path

from tests.compiler_support import (
    ATLAS_ID,
    COMPILER_VAULT,
    GIT_HEAD,
    EmptySearch,
    NoSources,
    checkout,
    view_for,
)

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader
from knot_base.adapters.eval_compiler import build_compiler_judgment, load_compiler_judgments
from knot_base.adapters.eval_corpus import load_corpus
from knot_base.adapters.importers import default_registry
from knot_base.adapters.knowledge_reader import KnowledgeReadSession
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.application.compiler import CompilerService
from knot_base.application.compiler_cache import CompilerCache
from knot_base.application.eval_compiler import score_compiler
from knot_base.domain.changes import Create, Replace
from knot_base.domain.compilation import ExistingArticle
from knot_base.domain.evaluation import CompilerObservationV1, ObservedElement, sha256_hex
from knot_base.domain.results import Ok

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "evaluation" / "v1"
ATLAS = COMPILER_VAULT / "atlas.md"


def test_corpus_judgments_extract_rich_required_slices() -> None:
    loaded = load_corpus("kb-eval-v1", FIXTURE, "smoke")
    assert isinstance(loaded, Ok)
    judgments = load_compiler_judgments(loaded.value)
    assert isinstance(judgments, Ok)
    assert len(judgments.value) == 1
    judgment = judgments.value[0]
    kinds = {item.kind for item in judgment.required_slices}
    assert {"table", "image", "code", "formula", "number"} <= kinds
    assert judgment.protected_literals


def test_original_bytes_are_retained_by_construction() -> None:
    loaded = load_corpus("kb-eval-v1", FIXTURE, "smoke")
    assert isinstance(loaded, Ok)
    judgments = load_compiler_judgments(loaded.value)
    assert isinstance(judgments, Ok)
    judgment = judgments.value[0]
    note = next(item for item in loaded.value.public_files if item.relative_path == "vault/smoke/smoke-note-06.md")
    elements = tuple(
        ObservedElement(
            kind=slice.kind,
            note_id=judgment.note_id,
            content_sha256=slice.content_sha256,
            disposition="active",
            start_byte=slice.start_byte,
            end_byte=slice.end_byte,
        )
        for slice in judgment.required_slices
    )
    observation = CompilerObservationV1(
        case_id=judgment.case_id,
        snapshot_digest=sha256_hex(note.data),
        actions=judgment.expected_actions,
        elements=elements,
        text_by_note=((judgment.note_id, note.data),),
    )
    report = score_compiler(judgment, observation)
    assert isinstance(report, Ok)
    assert report.value.outcome == "pass"
    assert report.value.table_retained and report.value.image_retained


def test_real_compiler_stage_preserves_rich_blocks(tmp_path: Path) -> None:
    view = view_for()
    parser = ObsidianMarkdownParser()
    session = KnowledgeReadSession(COMPILER_VAULT.resolve())
    opened = session.open()
    assert isinstance(opened, Ok)
    store_root = tmp_path / "data"
    cache = CompilerCache(DerivedStore(store_root), DerivedStoreReader(store_root))
    try:
        service = CompilerService(
            view,
            parser,
            session,
            NoSources(),
            default_registry(parser),
            EmptySearch(view.revision, view.generation),
            cache,
            git_head=GIT_HEAD,
            checkout_binding=checkout(),
        )
        staged = service.stage(ExistingArticle(ATLAS_ID), (), synthetic=True)
        assert isinstance(staged, Ok), staged
        draft = staged.value
        assert draft.status == "draft"
        assert draft.report.counters.protected_bytes > 0
        assert draft.report.counters.unresolved == 0
        assert draft.change is not None

        chunks: list[bytes] = []
        actions: list[str] = []
        for operation in draft.change.operations:
            if isinstance(operation, Create):
                actions.append("CREATE")
            elif isinstance(operation, Replace):
                actions.append("ENRICH")
            blob = getattr(operation, "blob", None)
            if blob is None:
                continue
            payload = cache.read_blob(blob)
            assert isinstance(payload, Ok)
            if getattr(operation, "artifact", "note") == "note":
                chunks.append(payload.value)
        joined = b"\n".join(chunks)
        for marker in (b"| Alpha", b"1,024.75", b"```mermaid", b"$r = \\alpha / \\beta$", b"![[assets/diagram.png"):
            assert marker in joined

        raw = ATLAS.read_bytes()
        judgment = build_compiler_judgment(
            case_id="atlas-real-stage",
            note_id=str(ATLAS_ID),
            raw=raw,
            expected_actions=tuple(dict.fromkeys(actions)),
            protected_literals=("1,024.75",),
        )
        elements = tuple(
            ObservedElement(
                kind=slice.kind,
                note_id=str(ATLAS_ID),
                content_sha256=slice.content_sha256,
                disposition="active" if raw[slice.start_byte : slice.end_byte] in joined else "missing",
                start_byte=slice.start_byte,
                end_byte=slice.end_byte,
            )
            for slice in judgment.required_slices
        )
        observation = CompilerObservationV1(
            case_id=judgment.case_id,
            snapshot_digest=sha256_hex(joined),
            actions=tuple(dict.fromkeys(actions)),
            elements=elements,
            text_by_note=((str(ATLAS_ID), joined),),
        )
        report = score_compiler(judgment, observation)
        assert isinstance(report, Ok)
        assert report.value.falsified_literals == 0
        assert report.value.table_retained and report.value.image_retained
    finally:
        session.close()
