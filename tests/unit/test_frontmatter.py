from __future__ import annotations

import pytest

from knot_base.domain.frontmatter import parse_frontmatter
from knot_base.domain.frontmatter_edit import locate_id_property
from knot_base.domain.limits import MAX_FRONTMATTER_BYTES

UUID = "65f2f872-b9f1-4e31-81d1-51328562b089"


def parse(raw: bytes):
    return parse_frontmatter(raw)


def entry_map(result):
    return {entry.key: entry for entry in result.frontmatter.entries}


def test_valid_frontmatter_extracts_id_and_spans() -> None:
    title = b'"\xd0\x90\xd1\x82\xd0\xbb\xd0\xb0\xd1\x81 \xf0\x9f\x8c\x8d \xce\xa9"'
    body = b'\ntags:\n  - reference\n  - "unicode-\xce\xa9"\n---\n\n# Body\n'
    raw = b'---\nid: "' + UUID.encode() + b'"\ntitle: ' + title + body
    result = parse(raw)
    assert result.frontmatter.status == "parsed"
    assert result.frontmatter.id_value == UUID
    assert result.body_start == raw.index(b"\n\n# Body") + 1
    entries = entry_map(result)
    assert entries["title"].scalar == "Атлас 🌍 Ω"
    assert entries["tags"].items == ("reference", "unicode-Ω")
    for entry in result.frontmatter.entries:
        assert raw[entry.span.start_byte : entry.span.end_byte].decode("utf-8")
        if entry.value_span is not None:
            assert raw[entry.value_span.start_byte : entry.value_span.end_byte].decode("utf-8")


def test_single_quoted_escaping_and_comments() -> None:
    raw = b"---\nid: '%s'\ntitle: 'It''s fine'  # comment\ntags: [a, 'b c', \"d\"]\n---\n" % UUID.encode()
    result = parse(raw)
    assert result.frontmatter.status == "parsed"
    entries = entry_map(result)
    assert entries["title"].scalar == "It's fine"
    assert entries["tags"].items == ("a", "b c", "d")


def test_block_scalar_and_mapping_preserve_spans() -> None:
    raw = b"---\ndescription: |\n  line one\n  line two\nowner:\n  name: Knot\n  team: Core\n---\n"
    result = parse(raw)
    entries = entry_map(result)
    assert entries["description"].kind == "block_scalar"
    assert "line one" in (entries["description"].scalar or "")
    assert entries["owner"].kind == "mapping"
    assert entries["owner"].mapping_keys == ("name", "team")


def test_crlf_and_bom_offsets_are_exact() -> None:
    raw = b"\xef\xbb\xbf---\r\nid: " + UUID.encode() + b"\r\ntags:\r\n  - one\r\n---\r\nbody"
    result = parse(raw)
    assert result.frontmatter.status == "parsed"
    assert result.frontmatter.id_value == UUID
    assert result.frontmatter.span is not None
    assert raw[result.frontmatter.span.start_byte : result.frontmatter.span.end_byte].startswith(b"\xef\xbb\xbf---\r\n")
    assert raw[result.body_start :] == b"body"


def test_absent_frontmatter_when_first_line_is_not_a_delimiter() -> None:
    for raw in (b"", b"\n---\nid: x\n---\n", b"# Heading\n", b"\xef\xbb\xbf# no fm\n"):
        result = parse(raw)
        assert result.frontmatter.status == "absent"
        assert result.body_start == 0
        assert result.frontmatter.span is None


def test_missing_closing_delimiter_is_opaque() -> None:
    raw = b"---\nid: " + UUID.encode() + b"\n# no close\n"
    result = parse(raw)
    assert result.frontmatter.status == "unparseable"
    assert result.frontmatter.id_value is None
    assert result.body_start == len(raw)
    assert [diagnostic.code for diagnostic in result.diagnostics] == ["frontmatter_unparseable"]


def test_oversized_frontmatter_keeps_body_after_delimiter() -> None:
    padding = b"# " + (b"x" * MAX_FRONTMATTER_BYTES) + b"\n"
    raw = b"---\n" + padding + b"---\nbody"
    result = parse(raw)
    assert result.frontmatter.status == "too_large"
    assert result.frontmatter.id_value is None
    assert raw[result.body_start :] == b"body"
    assert result.frontmatter.span is not None


def test_active_yaml_constructs_are_rejected() -> None:
    for body in (
        b"id: &anchor " + UUID.encode() + b"\n",
        b"id: *alias\n",
        b"id: !tag value\n",
        b"<<: {a: b}\n",
    ):
        raw = b"---\n" + body + b"---\nbody"
        result = parse(raw)
        assert result.frontmatter.status == "unparseable"
        assert result.frontmatter.id_value is None
        assert result.body_start == len(raw) - len(b"body")


def test_duplicate_id_is_unparseable_but_duplicate_tags_are_not_fatal() -> None:
    duplicate_id = b"---\nid: " + UUID.encode() + b"\nid: " + UUID.encode() + b"\n---\n"
    result = parse(duplicate_id)
    assert result.frontmatter.status == "unparseable"
    assert result.frontmatter.id_value is None
    assert "frontmatter_duplicate_key" in [item.code for item in result.diagnostics]

    duplicate_tags = b"---\nid: " + UUID.encode() + b"\ntags: [a]\ntags: [b]\n---\n"
    result = parse(duplicate_tags)
    assert result.frontmatter.status == "parsed"
    assert result.frontmatter.id_value == UUID


def test_invalid_utf8_frontmatter_is_unparseable() -> None:
    raw = b"---\nid: " + UUID.encode() + b"\ntitle: \xff\n---\nbody"
    result = parse(raw)
    assert result.frontmatter.status == "unparseable"
    assert result.body_start == len(raw) - len(b"body")


def test_locate_id_property_slices_match_original_bytes() -> None:
    raw = b"---\nid: " + UUID.encode() + b"\n---\n"
    result = parse(raw)
    location = locate_id_property(result.frontmatter)
    assert location is not None
    assert location.key_span is not None and location.value_span is not None
    assert raw[location.key_span.start_byte : location.key_span.end_byte] == b"id"
    assert raw[location.value_span.start_byte : location.value_span.end_byte] == UUID.encode()
    assert location.quoted is False


def test_locate_id_property_for_absent_id_points_at_insertion() -> None:
    raw = b"---\ntitle: Test\n---\nbody"
    result = parse(raw)
    location = locate_id_property(result.frontmatter)
    assert location is not None
    assert location.key_span is None
    assert location.insertion_offset < result.frontmatter.body_start


def test_locate_id_property_returns_none_for_unparseable() -> None:
    raw = b"---\nid: *alias\n---\n"
    result = parse(raw)
    assert locate_id_property(result.frontmatter) is None


def test_parser_does_not_mutate_input() -> None:
    raw = b"---\nid: " + UUID.encode() + b"\n---\n"
    original = bytes(raw)
    parse(raw)
    assert raw == original


@pytest.mark.parametrize("body", [b"id: null\n", b"id: [a]\n"])
def test_non_scalar_id_is_kept_but_not_usable(body: bytes) -> None:
    result = parse(b"---\n" + body + b"---\n")
    assert result.frontmatter.status == "parsed"
    assert result.frontmatter.id_value is None


def test_numeric_id_remains_a_raw_scalar() -> None:
    result = parse(b"---\nid: 123\n---\n")
    assert result.frontmatter.status == "parsed"
    assert result.frontmatter.id_value == "123"
