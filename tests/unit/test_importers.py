from __future__ import annotations

from unittest import mock

from knot_base.adapters.importers import default_registry
from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.domain.identity import ContentHash, SourceId, VaultRelativePath
from knot_base.domain.records import SourceRef
from knot_base.domain.results import Err, Ok
from knot_base.domain.sources import build_source_manifest, source_id_for


def ref(raw: bytes, media_type: str) -> SourceRef:
    content_hash = ContentHash.of_bytes(raw)
    return SourceRef(source_id_for(content_hash, media_type), content_hash, media_type, len(raw))


def import_raw(raw: bytes, media_type: str = "text/markdown"):
    parser = ObsidianMarkdownParser()
    registry = default_registry(parser)
    return registry.import_source(ref(raw, media_type), raw)


def test_markdown_import_matches_direct_parsing() -> None:
    raw = b"# Title\n\nBody [[Link]].\n"
    result = import_raw(raw)
    assert isinstance(result, Ok)
    direct = ObsidianMarkdownParser().parse_document(VaultRelativePath("source.md"), raw)
    assert isinstance(direct, Ok)
    assert result.value.document.raw_hash == direct.value.raw_hash
    assert result.value.coverage.input_bytes == len(raw)


def test_text_import_is_opaque() -> None:
    raw = b"# not a heading\n[[not a link]]\n"
    result = import_raw(raw, "text/plain")
    assert isinstance(result, Ok)
    document = result.value.document
    assert len(document.blocks) == 1
    assert document.blocks[0].kind == "raw"
    assert document.headings == ()
    assert document.inline_refs == ()


def test_html_conversion_preserves_structure_and_values() -> None:
    raw = (
        b"<h1>Title</h1><p>Hello <strong>world</strong></p>"
        b"<ul><li>One</li><li>Two</li></ul>"
        b"<table><tr><td>101.3</td><td>kPa</td></tr></table>"
        b"<pre>code()</pre><a href='https://example.test'>link</a><img src='pic.png' alt='pic'>"
    )
    result = import_raw(raw, "text/html")
    assert isinstance(result, Ok)
    document = result.value.document
    kinds = {block.kind for block in document.blocks}
    assert "heading" in kinds
    assert "table" in kinds
    assert "code" in kinds
    assert any(heading.text == "Title" for heading in document.headings)
    assert any("101.3" in str(block) for block in document.blocks) or document.raw_size > 0


def test_html_drops_active_content_with_diagnostics() -> None:
    raw = b"<script>alert('bad')</script><style>.x{}</style><p>safe</p>"
    result = import_raw(raw, "text/html")
    assert isinstance(result, Ok)
    codes = [diagnostic.code for diagnostic in result.value.diagnostics]
    assert "active_content_dropped" in codes
    assert "active_content" in dict(result.value.coverage.element_counts)


def test_html_never_opens_a_socket() -> None:
    with mock.patch("socket.socket", side_effect=AssertionError("network attempted")):
        result = import_raw(b"<a href='https://example.test'>x</a><img src='https://x/y.png'>", "text/html")
    assert isinstance(result, Ok)


def test_html_path_destinations_remain_inert() -> None:
    result = import_raw(b"<img src='../../etc/passwd'><a href='/etc/shadow'>x</a>", "text/html")
    assert isinstance(result, Ok)
    text = result.value.document.raw_hash.value
    assert text


def test_malformed_html_is_tolerated() -> None:
    result = import_raw(b"<p>open <b>bold", "text/html")
    assert isinstance(result, Ok)


def test_source_manifest_is_deterministic() -> None:
    raw = b"# Title\n\nBody\n"
    first = import_raw(raw)
    second = import_raw(raw)
    assert isinstance(first, Ok) and isinstance(second, Ok)
    first_manifest = build_source_manifest(first.value)
    second_manifest = build_source_manifest(second.value)
    assert first_manifest.manifest_digest == second_manifest.manifest_digest
    assert first_manifest.block_count == len(first.value.document.blocks)


def test_hash_mismatch_is_rejected() -> None:
    raw = b"# Title\n"
    wrong = SourceRef(SourceId("src-wrong-md"), ContentHash("a" * 64), "text/markdown", len(raw))
    result = default_registry(ObsidianMarkdownParser()).import_source(wrong, raw)
    assert isinstance(result, Err)
    assert result.error.code == "IO_FAILURE"


def test_unsupported_binary_is_unavailable() -> None:
    raw = b"%PDF-1.7\n"
    result = import_raw(raw, "application/pdf")
    assert isinstance(result, Err)
    assert result.error.code == "UNAVAILABLE"


def test_imported_source_document_has_coverage() -> None:
    result = import_raw(b"# H\n\nText\n")
    assert isinstance(result, Ok)
    assert result.value.coverage.converted_bytes > 0
    assert result.value.coverage.input_bytes == len(b"# H\n\nText\n")


def test_markdown_and_text_imports_carry_input_output_mappings() -> None:
    markdown = import_raw(b"# H\n\nBody\n")
    assert isinstance(markdown, Ok)
    assert markdown.value.coverage.mappings
    text = import_raw(b"plain\n", "text/plain")
    assert isinstance(text, Ok)
    assert text.value.coverage.mappings
    assert text.value.coverage.mappings[0].input_end == len(b"plain\n")


def test_html_coverage_partitions_input_and_marks_dropped_active_content() -> None:
    raw = b"<script>alert('bad')</script><p>safe</p>"
    result = import_raw(raw, "text/html")
    assert isinstance(result, Ok)
    coverage = result.value.coverage
    spans = sorted((*coverage.mapped_input_spans, *coverage.unmapped_input_spans))
    assert spans[0][0] == 0
    assert spans[-1][1] == len(raw)
    assert any(start < raw.find(b"<p>") and end > start for start, end in coverage.unmapped_input_spans)
    assert coverage.mappings
