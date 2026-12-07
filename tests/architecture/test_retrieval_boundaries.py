from __future__ import annotations

import ast
import dataclasses
import inspect
from pathlib import Path

from knot_base.bootstrap import ReadAnalysisBundle
from knot_base.ports import (
    ContextBuilder,
    DocumentParser,
    GraphIndex,
    LexicalIndex,
    RetrievalProvider,
    RetrievalStrategy,
    SemanticIndex,
    StructuralIndex,
    StructuredDocumentParser,
)

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = ROOT / "src" / "knot_base" / "domain"
NEW_DOMAIN_MODULES = (
    "structure.py",
    "indexes.py",
    "retrieval.py",
    "context.py",
    "limits.py",
    "diagnostics.py",
    "vault.py",
    "markdown.py",
    "frontmatter.py",
    "frontmatter_edit.py",
    "markdown_scanner.py",
    "inline.py",
    "search_tokens.py",
    "retrieval_index.py",
    "knowledge.py",
    "knowledge_graph.py",
    "provenance.py",
    "tree_builder.py",
    "segmentation.py",
    "manifest.py",
    "links.py",
    "compilation.py",
    "compilation_codec.py",
)
WRITER_CAPABILITIES = {"ChangeApplier", "ApprovalGateway", "ApplyPermit"}


def _annotations(value: object) -> str:
    if isinstance(value, type):
        methods = [
            inspect.signature(member)
            for name, member in inspect.getmembers(value)
            if not name.startswith("_") and callable(member)
        ]
    else:
        methods = [inspect.signature(value)]
    return " ".join(str(signature) for signature in methods)


def test_new_domain_modules_do_not_import_edges_runtime_or_logging() -> None:
    for filename in NEW_DOMAIN_MODULES:
        source = (DOMAIN / filename).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("knot_base.") or alias.name.startswith("knot_base.domain")
                    assert alias.name not in {"logging", "os", "pathlib", "subprocess", "socket"}
            elif isinstance(node, ast.ImportFrom):
                target = node.module or ""
                assert not target.startswith("knot_base.") or target.startswith("knot_base.domain")
                assert target not in {"logging", "os", "pathlib", "subprocess", "socket"}


def test_retrieval_interfaces_cannot_reach_the_canonical_writer() -> None:
    from knot_base.application.compiler import CompilerService
    from knot_base.ports import CompilerArtifactStore, LLMProvider, SourceByteReader

    for protocol in (
        DocumentParser,
        StructuredDocumentParser,
        RetrievalProvider,
        RetrievalStrategy,
        ContextBuilder,
        StructuralIndex,
        LexicalIndex,
        SemanticIndex,
        GraphIndex,
        CompilerArtifactStore,
        SourceByteReader,
        LLMProvider,
        CompilerService,
    ):
        rendered = _annotations(protocol)
        assert not any(capability in rendered for capability in WRITER_CAPABILITIES)


def test_parser_and_retrieval_remain_separate_interfaces() -> None:
    parser_methods = {name for name, _ in inspect.getmembers(DocumentParser, predicate=inspect.isfunction)}
    retrieval_methods = {name for name, _ in inspect.getmembers(RetrievalProvider, predicate=inspect.isfunction)}
    strategy_methods = {name for name, _ in inspect.getmembers(RetrievalStrategy, predicate=inspect.isfunction)}
    assert "parse" in parser_methods
    assert "search" not in parser_methods and "retrieve" not in parser_methods
    structured_methods = {
        name for name, _ in inspect.getmembers(StructuredDocumentParser, predicate=inspect.isfunction)
    }
    assert "parse_document" in structured_methods
    assert "search" not in structured_methods and "retrieve" not in structured_methods
    assert "search" in retrieval_methods and "parse" not in retrieval_methods
    assert "retrieve" in strategy_methods and "parse" not in strategy_methods
    assert RetrievalProvider not in DocumentParser.__mro__
    assert DocumentParser not in RetrievalProvider.__mro__


def test_optional_hhkr_components_are_absent_by_default() -> None:
    defaults = {field.name: field.default for field in dataclasses.fields(ReadAnalysisBundle)}
    for name in (
        "embeddings",
        "llm",
        "structural",
        "lexical",
        "semantic",
        "retrieval_strategy",
        "context_builder",
        "inventory",
    ):
        assert defaults[name] is None


def test_new_domain_modules_do_not_format_user_or_source_text() -> None:
    for filename in NEW_DOMAIN_MODULES:
        source = (DOMAIN / filename).read_text(encoding="utf-8")
        assert "print(" not in source
        assert "logging." not in source
        assert ".emit(" not in source
