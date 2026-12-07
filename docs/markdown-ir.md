# Obsidian Markdown IR

`src/knot_base/domain/markdown.py` defines the loss-aware intermediate representation.
Source bytes are the authority; every derived value points back to an exact byte span.

## Schema

- `MARKDOWN_IR_SCHEMA_VERSION = 1`, `OBSIDIAN_PARSER_VERSION = "obsidian-md-v1"`.
- `MarkdownDocument` contains `raw_hash`, `raw_size`, `newline_style`, frontmatter,
  blocks, headings, block anchors, inline references, coverage, diagnostics and a
  `limit_reached` flag.
- `MarkdownBlock.kind` is one of: heading, paragraph, list, table, code, formula, image,
  diagram, callout, quote, citation, link, attachment, raw, html_comment, footnote,
  thematic_break.
- `to_structural_block_kind` maps html_comment/footnote/thematic_break to `raw`; other
  kinds map to the same-named v1-01 structural kind.

## Recognition order

At each non-blank line the scanner checks: fenced code, indented code, block formula,
ATX heading, setext heading, GFM table, blockquote/callout, list, HTML comment,
footnote, image/embed-only paragraph, thematic break, then paragraph. Blocks partition
the body contiguously; leading blank lines belong to the following block and trailing
blank lines become a final raw block.

## Frontmatter

The first line must be `---` (after an optional BOM). A closing `---` or `...` ends the
region. The parser supports plain/single/double scalars, booleans, null, numbers as raw
strings, block sequences, flow sequences, literal/folded block scalars and one-level
nested mappings. Anchors, aliases, tags and merge keys are rejected as `unparseable`.
Duplicate `id` is fatal to identity extraction; other duplicate keys are reported.

## Spans and coverage

`SourceSpan` is half-open over UTF-8 bytes with 1-based lines and 0-based Unicode
columns. `LineIndex` is the only sanctioned byte/line/column helper. `CoverageReport`
requires contiguous, non-overlapping regions starting at byte 0 and ending at the file
size. `exempt_spans` record code/HTML/math spans that were intentionally not link-scanned.

## Inline references

Wikilinks (`[[target|alias]]`, `[[target#heading]]`, `[[target#^block]]`), embeds
(`![[...]]`), Markdown links/images, citations (`[@key, locator]`), footnote references,
inline math and autolinks are recognised. Links inside fenced/indented code, inline code,
HTML comments and math are inert data. Nothing is resolved, fetched or executed here.

## Limits

`MAX_NOTE_BYTES`, `MAX_FRONTMATTER_BYTES`, `MAX_BLOCKS_PER_NOTE`, `MAX_BLOCK_BYTES`,
`MAX_INLINE_REFS_PER_BLOCK`, `MAX_LINK_TARGET_CHARS` and `MAX_DIAGNOSTICS_PER_RUN` bound
work. Unclosed fences, math, comments and oversized constructs become diagnostics with
spans; the scan still produces a total partition.

## Diagnostics

Codes include `unclosed_fence`, `unclosed_math`, `unclosed_html_comment`,
`duplicate_heading`, `empty_heading_text`, `duplicate_block_id`, `invalid_utf8_content`,
`parse_limit_reached`, `frontmatter_unparseable`, `frontmatter_duplicate_key`,
`unclosed_wikilink`, `empty_link_target`, `link_target_too_long` and
`malformed_embed`.

## Example

`tests/fixtures/rich-vault/ru-en-rich.md` exercises Russian+English headings, a numeric
table with escaped pipes, an image embed, Mermaid, block and inline formulas, fenced
code with a fake link, a callout, a footnote, citations, a block id, duplicate headings,
broken links, a case-mismatch link and an ambiguous shortest-path link.
