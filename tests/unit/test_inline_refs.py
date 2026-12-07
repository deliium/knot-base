from __future__ import annotations

from pathlib import Path

import pytest

from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.markdown import MarkdownDocument
from knot_base.domain.results import Ok

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "vault"


def parse(raw: bytes) -> MarkdownDocument:
    result = ObsidianMarkdownParser().parse_document(VaultRelativePath("note.md"), raw)
    assert isinstance(result, Ok), result
    return result.value


def codes(document: MarkdownDocument) -> list[str]:
    return [diagnostic.code for diagnostic in document.diagnostics]


def test_wikilinks_aliases_headings_and_block_refs() -> None:
    document = parse(b"See [[Topics/Measurements#Calibration|the section]] and [[Atlas#^anchor]].\n")
    refs = [ref for ref in document.inline_refs if ref.kind == "wikilink"]
    assert len(refs) == 2
    first = refs[0].wikilink
    second = refs[1].wikilink
    assert first is not None and first.path_part == "Topics/Measurements"
    assert first.heading == "Calibration" and first.alias == "the section"
    assert second is not None and second.block_id == "anchor"


def test_embeds_and_block_upgrades() -> None:
    image = parse(b"![[assets/pic.png]]\n")
    assert image.blocks[0].kind == "image"
    assert image.inline_refs[0].kind == "embed"
    attachment = parse(b"![[document.pdf]]\n")
    assert attachment.blocks[0].kind == "attachment"
    link = parse(b"[[Note]]\n")
    assert link.blocks[0].kind == "link"
    citation = parse(b"[@doe2024]\n")
    assert citation.blocks[0].kind == "citation"


def test_markdown_links_images_titles_and_escapes() -> None:
    document = parse(b'[text](https://example.test "Title") and ![alt](pic.png) and \\[not](x)\n')
    links = [ref for ref in document.inline_refs if ref.kind in {"markdown_link", "image"}]
    assert len(links) == 2
    assert links[0].markdown_link is not None
    assert links[0].markdown_link.destination == "https://example.test"
    assert links[0].markdown_link.title == "Title"
    assert links[1].kind == "image"


def test_citations_with_locators_and_multiple_keys() -> None:
    document = parse(b"Evidence [@doe2024, p. 12] and [@a; @b]\n")
    citations = [ref for ref in document.inline_refs if ref.kind == "citation"]
    assert len(citations) == 3
    assert citations[0].citation_key == "doe2024"
    assert citations[0].citation_locator == "p. 12"
    assert {ref.citation_key for ref in citations[1:]} == {"a", "b"}


def test_footnote_references_are_recorded() -> None:
    document = parse(b"Text with a footnote.[^one]\n\n[^one]: note\n")
    refs = [ref for ref in document.inline_refs if ref.kind == "footnote_ref"]
    assert refs and refs[0].footnote_label == "one"


def test_fake_links_in_code_and_html_comments_are_inert() -> None:
    raw = b"```text\n[[Not/A/Link]]\n```\n\nInline `[[Also/Not]]` and <!-- [[Hidden]] --> here.\n"
    document = parse(raw)
    assert document.inline_refs == ()
    assert any(block.kind == "code" for block in document.blocks)


def test_math_hides_link_syntax_but_records_inline_math() -> None:
    document = parse(b"Formula $[[Not]] + x$ and [[Real]]\n")
    kinds = [ref.kind for ref in document.inline_refs]
    assert "math_inline" in kinds
    wikilinks = [ref for ref in document.inline_refs if ref.kind == "wikilink"]
    assert len(wikilinks) == 1


def test_malformed_and_empty_targets_are_diagnosed() -> None:
    unclosed = parse(b"[[open\n")
    assert "unclosed_wikilink" in codes(unclosed)
    empty = parse(b"[[]]\n")
    assert "empty_link_target" in codes(empty)


def test_oversized_target_is_rejected() -> None:
    document = parse(b"[[" + b"a" * 2000 + b"]]\n")
    assert "link_target_too_long" in codes(document)
    assert document.inline_refs == ()


def test_references_are_sorted_and_inside_blocks() -> None:
    document = parse(b"# Head\n\nFirst [[A]] then [[B]].\n\nSecond [[C]].\n")
    starts = [ref.span.start_byte for ref in document.inline_refs]
    assert starts == sorted(starts)
    for ref in document.inline_refs:
        assert any(
            block.span.start_byte <= ref.span.start_byte and ref.span.end_byte <= block.span.end_byte
            for block in document.blocks
        )


def test_coverage_is_complete_and_exempt_spans_are_inside_blocks() -> None:
    document = parse(b"---\nid: 65f2f872-b9f1-4e31-81d1-51328562b089\n---\n\n# H\n\n`code` and $x$\n")
    assert (
        document.coverage.covered_bytes
        == document.raw_size
        == len(b"---\nid: 65f2f872-b9f1-4e31-81d1-51328562b089\n---\n\n# H\n\n`code` and $x$\n")
    )
    assert document.coverage.regions[0].kind == "frontmatter"
    for span in document.coverage.exempt_spans:
        assert any(
            region.span.start_byte <= span.start_byte and span.end_byte <= region.span.end_byte
            for region in document.coverage.regions
        )


def test_atlas_fixture_parses_with_inert_code_link() -> None:
    raw = (FIXTURE / "Atlas.md").read_bytes()
    document = parse(raw)
    assert document.raw_size == len(raw)
    text = raw
    assert b"[[Not/A/Link]]" in text
    assert not any(ref.wikilink is not None and ref.wikilink.path_part == "Not/A/Link" for ref in document.inline_refs)
    assert any(
        ref.kind == "embed" and ref.wikilink is not None and ref.wikilink.path_part == "assets/specimen.png"
        for ref in document.inline_refs
    )
    assert any(ref.kind == "citation" for ref in document.inline_refs)


@pytest.mark.parametrize("raw", [b"", b"\n", b"---\nid: 65f2f872-b9f1-4e31-81d1-51328562b089\n---\n"])
def test_small_documents_parse(raw: bytes) -> None:
    document = parse(raw)
    assert document.raw_size == len(raw)
    assert document.coverage.covered_bytes == len(raw)
