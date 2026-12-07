from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from knot_base.adapters.markdown_parser import ObsidianMarkdownParser
from knot_base.domain.identity import VaultRelativePath
from knot_base.domain.markdown import document_to_payload
from knot_base.domain.results import Ok

ALPHABET = [*list("ab \n\r\t#*-+|`$[]()<>!:_^~\\'\".,;"), "Ж", "Ω", "🌍", "—"]


@st.composite
def markdown_text(draw: st.DrawFn) -> str:
    return draw(st.text(alphabet=ALPHABET, min_size=0, max_size=180))


@given(markdown_text())
def test_spans_partition_the_source(text: str) -> None:
    raw = text.encode("utf-8")
    result = ObsidianMarkdownParser().parse_document(VaultRelativePath("note.md"), raw)
    assert isinstance(result, Ok)
    document = result.value
    cursor = 0
    for block in document.blocks:
        assert block.span.start_byte == cursor
        assert 0 <= block.span.start_byte < block.span.end_byte <= len(raw)
        cursor = block.span.end_byte
        block.span.start_byte.to_bytes(8, "little")
        assert raw[block.span.start_byte : block.span.end_byte].decode("utf-8") is not None
    assert cursor == len(raw)
    assert document.coverage.covered_bytes == len(raw)


@given(markdown_text())
def test_parsing_is_deterministic(text: str) -> None:
    raw = text.encode("utf-8")
    parser = ObsidianMarkdownParser()
    first = parser.parse_document(VaultRelativePath("note.md"), raw)
    second = parser.parse_document(VaultRelativePath("note.md"), raw)
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert document_to_payload(first.value) == document_to_payload(second.value)
