from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from tests.compiler_support import (
    ATLAS_ID,
    COMPILER_VAULT,
    GIT_HEAD,
    NoSources,
    checkout,
    view_for,
)

from knot_base.adapters.derived_store import DerivedStore, DerivedStoreReader
from knot_base.adapters.importers import default_registry
from knot_base.adapters.knowledge_reader import KnowledgeReadSession
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.application.compiler import CompilerService
from knot_base.application.compiler_cache import CompilerCache
from knot_base.domain.compilation import ExistingArticle
from knot_base.domain.identity import Revision
from knot_base.domain.results import Ok, Result, ok
from knot_base.domain.retrieval import RetrievalLevel, RetrievalRequest, RetrievalResult
from knot_base.domain.retrieval_index import SearchOptions, SearchResponse


@dataclass
class CountingSearch:
    revision: Revision
    generation: str
    calls: int = field(default=0)

    def search(self, request: RetrievalRequest, options: SearchOptions) -> Result[SearchResponse]:
        del options
        self.calls += 1
        level: RetrievalLevel = request.level
        result = RetrievalResult(
            schema_version=1,
            query=request.query,
            at=request.at,
            level=level,
            candidates=(),
            abstained=True,
            diagnostics=("NO_EVIDENCE",),
        )
        return ok(
            SearchResponse(
                schema_version=1,
                revision=self.revision,
                generation=self.generation,
                requested_level=level,
                effective_level=level,
                result=result,
                hits=(),
                partial=False,
            )
        )


def test_decisions_checkpoint_avoids_repeat_retrieval(tmp_path: Path) -> None:
    view = view_for()
    parser = ObsidianMarkdownParser()
    session = KnowledgeReadSession(COMPILER_VAULT.resolve())
    opened = session.open()
    assert isinstance(opened, Ok), opened
    search = CountingSearch(view.revision, view.generation)
    store_root = tmp_path / "data"
    cache = CompilerCache(DerivedStore(store_root), DerivedStoreReader(store_root))
    try:
        service = CompilerService(
            view,
            parser,
            session,
            NoSources(),
            default_registry(parser),
            search,
            cache,
            git_head=GIT_HEAD,
            checkout_binding=checkout(),
        )
        first = service.analyse(ExistingArticle(ATLAS_ID), use_inference=False)
        assert isinstance(first, Ok), first
        calls_after_first = search.calls
        assert calls_after_first > 0
        second = service.analyse(ExistingArticle(ATLAS_ID), use_inference=False)
        assert isinstance(second, Ok), second
        assert search.calls == calls_after_first
        assert first.value[1] == second.value[1]
    finally:
        session.close()
