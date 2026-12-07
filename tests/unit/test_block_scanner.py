from __future__ import annotations

from knot_base.domain.markdown_scanner import scan_blocks


def scan(raw: bytes):
    return scan_blocks(raw, 0)


def kinds(result) -> list[str]:
    return [block.kind for block in result.blocks]


def test_atx_and_setext_headings() -> None:
    raw = b"# One\ntext\n\nTwo\n===\n\n### Three ###\n"
    result = scan(raw)
    headings = [block for block in result.blocks if block.kind == "heading"]
    assert [block.level for block in headings] == [1, 1, 3]
    assert headings[0].heading_text == "One"
    assert headings[1].heading_text == "Two"
    assert headings[2].heading_text == "Three"
    assert result.headings[1].setext is True


def test_duplicate_headings_get_distinct_anchors() -> None:
    result = scan(b"# Same\n\n# Same\n")
    anchors = [heading.anchor for heading in result.headings]
    assert anchors == ["same", "same-1"]
    assert "duplicate_heading" in [item.code for item in result.diagnostics]


def test_fenced_code_mermaid_math_and_unclosed_fence() -> None:
    raw = b"```python\nx = 1\n```\n\n```mermaid\ngraph TD\n```\n\n```math\nx\n```\n"
    assert kinds(scan(raw)) == ["code", "diagram", "formula"]
    unclosed = scan(b"```\nno close\n")
    assert "unclosed_fence" in [item.code for item in unclosed.diagnostics]


def test_block_and_inline_formulas() -> None:
    raw = b"$$x=1$$\n\n$$\na=b\n$$\n\ntext $c$\n"
    result = scan(raw)
    assert kinds(result) == ["formula", "formula", "paragraph"]


def test_table_alignment_and_escaped_pipes_are_preserved() -> None:
    raw = b"| Quantity | Symbol | Value |\n|---|---|:---:|\n| Pressure | `a \\| b` | 101.3 |\n\n"
    result = scan(raw)
    table = result.blocks[0]
    assert table.kind == "table"
    assert table.table_alignments == ("none", "none", "center")
    text = raw[table.span.start_byte : table.span.end_byte]
    assert b"`a \\| b`" in text
    assert b"101.3" in text


def test_callout_and_plain_quote() -> None:
    raw = b"> [!warning] Careful\n> body\n\n> plain quote\n"
    result = scan(raw)
    assert result.blocks[0].kind == "callout"
    assert result.blocks[0].callout_type == "warning"
    assert result.blocks[1].kind == "quote"


def test_nested_lists_and_continuation() -> None:
    raw = b"- one\n  - nested\n- two\n  continuation\n"
    result = scan(raw)
    assert result.blocks[0].kind == "list"
    assert raw[result.blocks[0].span.start_byte : result.blocks[0].span.end_byte].count(b"- ") == 3


def test_html_comment_footnote_block_id_and_thematic_break() -> None:
    raw = b"<!-- hidden -->\n\n[^1]: note\n  continuation\n\nParagraph ^anchor\n\n---\n"
    result = scan(raw)
    assert kinds(result) == ["html_comment", "footnote", "paragraph", "thematic_break"]
    assert result.blocks[2].block_id == "anchor"
    assert result.block_anchors[0].block_id == "anchor"


def test_duplicate_block_id_is_reported() -> None:
    result = scan(b"One ^same\n\nTwo ^same\n")
    assert "duplicate_block_id" in [item.code for item in result.diagnostics]


def test_unclosed_html_comment_and_math() -> None:
    comment = scan(b"<!-- open\nstill")
    assert "unclosed_html_comment" in [item.code for item in comment.diagnostics]
    math = scan(b"$$\nopen\n")
    assert "unclosed_math" in [item.code for item in math.diagnostics]


def test_invalid_utf8_line_is_opaque() -> None:
    raw = b"ok\n\n\xff\xfe\n\nafter\n"
    result = scan(raw)
    assert "invalid_utf8_content" in [item.code for item in result.diagnostics]
    assert any(block.kind == "raw" for block in result.blocks)


def test_leading_blank_lines_belong_to_the_first_block() -> None:
    raw = b"\n\n# Heading\n"
    result = scan(raw)
    assert result.blocks[0].span.start_byte == 0
    assert raw[result.blocks[0].span.start_byte : result.blocks[0].span.end_byte].startswith(b"\n\n")


def test_coverage_partition_is_exact() -> None:
    raw = (
        b"\n# Title\n\nA paragraph with [[link]].\n\n"
        b"| a | b |\n|---|---|\n| 1 | 2 |\n\n"
        b"```mermaid\ngraph TD\n```\n\nTail ^id\n"
    )
    result = scan(raw)
    cursor = 0
    for block in result.blocks:
        assert block.span.start_byte == cursor
        assert block.span.end_byte > block.span.start_byte
        cursor = block.span.end_byte
    assert cursor == len(raw)


def test_crlf_bytes_stay_exact() -> None:
    raw = b"# Title\r\n\r\nText\r\n"
    result = scan(raw)
    assert result.blocks[0].span.start_byte == 0
    assert raw[result.blocks[1].span.start_byte : result.blocks[1].span.end_byte] == b"\r\nText\r\n"


def test_empty_body_has_no_blocks() -> None:
    result = scan_blocks(b"", 0)
    assert result.blocks == ()
    assert result.headings == ()
