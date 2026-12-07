from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tests.retrieval_support import knowledge_view

from knot_base.adapters.importers import default_registry
from knot_base.adapters.knowledge_reader import KnowledgeReadSession
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.application.compiler_snapshot import freeze_inputs
from knot_base.application.retrieval_snapshot import RetrievalSnapshot
from knot_base.domain.changes import CheckoutBinding
from knot_base.domain.compilation import CompilationSnapshot, ExistingArticle
from knot_base.domain.identity import ContentHash, NoteId, Revision, SourceId, VaultFingerprint
from knot_base.domain.records import SourceRef
from knot_base.domain.results import Err, Error, Ok, Result, err, ok
from knot_base.domain.retrieval import RetrievalLevel, RetrievalRequest, RetrievalResult
from knot_base.domain.retrieval_index import SearchOptions, SearchResponse

FIXTURES = Path(__file__).parent / "fixtures"
COMPILER_VAULT = FIXTURES / "compiler-vault"
ATLAS_ID = NoteId.parse("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
CONCEPT_ID = NoteId.parse("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
GIT_HEAD = "0" * 40


@dataclass(frozen=True)
class NoSources:
    def read_by_id(self, source_id: SourceId, limit: int) -> Result[tuple[SourceRef, bytes]]:
        del source_id, limit
        return err("NOT_FOUND")


def checkout() -> CheckoutBinding:
    return CheckoutBinding(VaultFingerprint.for_root(Path("/fixture")), 1, 2)


def snapshot_for(vault: Path = COMPILER_VAULT, note_id: NoteId = ATLAS_ID) -> CompilationSnapshot:
    view = knowledge_view(vault)
    parser = ObsidianMarkdownParser()
    session = KnowledgeReadSession(vault.resolve())
    opened = session.open()
    assert isinstance(opened, Ok), opened
    try:
        frozen = freeze_inputs(
            ExistingArticle(note_id),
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
        return frozen.value
    finally:
        session.close()


@dataclass(frozen=True)
class EmptySearch:
    revision: Revision
    generation: str

    def search(self, request: RetrievalRequest, options: SearchOptions) -> Result[SearchResponse]:
        del options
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
            )
        )


@dataclass(frozen=True)
class FailingSearch:
    def search(self, request: RetrievalRequest, options: SearchOptions) -> Result[SearchResponse]:
        del request, options
        return Err(Error("NOT_FOUND"))


def view_for(vault: Path = COMPILER_VAULT) -> RetrievalSnapshot:
    return knowledge_view(vault)
