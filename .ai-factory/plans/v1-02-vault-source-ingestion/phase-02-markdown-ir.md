# Phase 2: Obsidian Markdown intermediate representation

Plan: [index.md](index.md)
Tasks: 6–9
Depends on: Phase 1 / Tasks 2 and 5; v1-01 `domain/structure.py`, `domain/identity.py`

## Objective

Produce a deterministic, loss-aware intermediate representation of Obsidian Markdown
that keeps exact byte spans for frontmatter and every block, detects rich elements without
normalizing them, and proves byte coverage. No tree, link resolution or storage yet.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/domain/structure.py` | `SourceSpan`, `detect_newline_style`, `STRUCTURAL_BLOCK_KINDS`, `MAX_HEADING_DEPTH` | IR blocks must map onto these kinds and use the same span/newline semantics. |
| `src/knot_base/domain/identity.py` | `ContentHash.of_bytes`, `VaultRelativePath` | Per-block content hashes and relative note paths. |
| `src/knot_base/domain/records.py` | `ParsedDocument`, `Block`, `SourceRef` | Existing generic parse contract; v1-02 adds a richer interface instead of overloading it. |
| `src/knot_base/ports.py` | `DocumentParser` | Keep generic parser; add `StructuredDocumentParser` without writer capability. |
| `tests/fixtures/vault/Atlas.md` | Tables, escaped pipe, image embed, Mermaid, formulas, callout, citation, block id | Real fixture evidence for the block scanner. |
| `tests/fixtures/vault/Topics/Measurements.md` | Unicode degree sign, escaped pipe, wikilinks, block reference | Cross-note links and anchor cases. |
| `docs/vault-format.md` | Canonical Markdown/YAML rules | Frontmatter and preservation boundaries. |
| `docs/threat-model.md` | T1 (active content/YAML), T12 (oversized input) | Parser bounds and YAML restrictions. |
| `tests/architecture/test_retrieval_boundaries.py` | `NEW_DOMAIN_MODULES`, parser/retrieval separation | New domain modules must stay pure and parser must not reach the writer. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/markdown.py` | create | IR schema, block/heading/frontmatter/inline/coverage values, kind mapping, parser protocol payload. |
| `src/knot_base/domain/frontmatter.py` | create | Bounded YAML-subset frontmatter scanner/parser with exact spans and no re-serialization. |
| `src/knot_base/domain/markdown_scanner.py` | create | Pure line/block scanner over bytes. |
| `src/knot_base/domain/inline.py` | create | Pure inline reference scanner and masking for code/HTML/math. |
| `src/knot_base/ports.py` | modify | Add `StructuredDocumentParser`. |
| `src/knot_base/adapters/markdown_parser.py` | create | Compose frontmatter + block + inline scanners into `MarkdownDocument`. |
| `tests/unit/test_markdown_ir.py` | create | IR validation and kind mapping. |
| `tests/unit/test_frontmatter.py` | create | YAML subset, bounds, CRLF/BOM, raw-span fidelity. |
| `tests/unit/test_block_scanner.py` | create | Every rich block type, coverage and unclosed constructs. |
| `tests/unit/test_inline_refs.py` | create | Wikilinks/embeds/links/citations, code/HTML/math masking. |
| `tests/property/test_markdown_spans.py` | create | Hypothesis partition/decode/determinism properties. |
| `tests/architecture/test_retrieval_boundaries.py` | modify | Include `StructuredDocumentParser` and new domain modules in purity/separation checks. |

## Task 6: Define the Markdown IR and parser contracts

### Intent

Fix the IR shape and invariants before scanners exist so the tree builder, coverage
report and later compiler consume one loss-aware representation.

### Implementation Steps

1. Create `src/knot_base/domain/markdown.py` with:
   - `MARKDOWN_IR_SCHEMA_VERSION = 1`
   - `OBSIDIAN_PARSER_VERSION = "obsidian-md-v1"`
   - `IrBlockKind = Literal["heading", "paragraph", "list", "table", "code", "formula",
     "image", "diagram", "callout", "quote", "citation", "link", "attachment", "raw",
     "html_comment", "footnote", "thematic_break"]`
   - `TableAlignment = Literal["none", "left", "center", "right"]`
   - `to_structural_block_kind(kind: IrBlockKind) -> StructuralBlockKind` with:
     `html_comment`, `footnote`, `thematic_break` → `raw`; every other kind maps to the
     same-named v1-01 kind. The function is total and unit-tested.
   - `MarkdownBlock(kind, span, content_hash, ordinal, level=None, heading_text=None,
     anchor=None, block_id=None, fence_info=None, table_alignments=(), callout_type=None,
     inline_refs=())`:
     - `span` nonempty and inside the raw bytes (validated by the document);
     - `level` required only for `heading` and in `1..6`;
     - `table_alignments` nonempty only for `table`;
     - `callout_type` only for `callout`;
     - `content_hash == ContentHash.of_bytes(raw_slice)` is asserted when the document is
       constructed (builder helper).
   - `HeadingRecord(level, text, anchor, span, setext: bool, block_id)`; `text` is the
     decoded heading text for anchor matching, never used to rewrite source.
   - `BlockAnchor(block_id, span)`.
   - `FrontmatterStatus = Literal["absent", "parsed", "unparseable", "too_large"]`;
     `FrontmatterEntry(key, kind, span, scalar=None, items=(), mapping_keys=())` with
     `kind: Literal["scalar", "sequence", "mapping", "block_scalar", "null", "unsupported"]`.
   - `Frontmatter(status, span, raw_hash, body_start, entries, id_value)`; validation:
      `body_start` in `0..len(raw)`; only `absent` has no region and starts the body at
      byte 0. Recognized frontmatter retains its region/hash independently of whether
      property extraction succeeded. `id_value` is available only for a parsed scalar;
      distinguish a missing key from an existing non-scalar or null entry.
   - `InlineRefKind = Literal["wikilink", "embed", "markdown_link", "image", "citation",
     "footnote_ref", "math_inline", "autolink"]`
   - `WikilinkTarget(path_part, heading, block_id, alias)`; `MarkdownLinkTarget(text,
     destination, title, is_image)`.
   - `InlineRef(kind, span, wikilink=None, markdown_link=None, citation_key=None,
     citation_locator=None, footnote_label=None)` with exactly the payload required by
     `kind`.
   - `CoverageRegion(kind: Literal["frontmatter", "block"], span)` and
     `CoverageReport(regions, exempt_spans, unmapped_spans, total_bytes, covered_bytes)`
     with `__post_init__`: regions are in order, non-overlapping, start at `0`, end at
     `total_bytes`, `covered_bytes == total_bytes`, exempt spans lie inside regions, and
     no span is empty. Empty regions are allowed only when `total_bytes == 0`.
     `unmapped_spans` is reserved for importers (always empty for native Markdown).
   - `MarkdownDocument(schema_version, parser_version, raw_hash, raw_size, newline_style,
     frontmatter, blocks, headings, block_anchors, inline_refs, coverage, diagnostics,
     limit_reached)` with `__post_init__`:
     - `schema_version == 1`, nonempty `parser_version`, `raw_size >= 0`;
     - `raw_hash` matches the bytes supplied to the builder (builder responsibility);
     - block ordinals are `0..N-1` in order and spans strictly increase;
     - heading/block-anchor/inline-ref tuples are sorted by span start;
     - every inline ref is inside a block; every heading is inside a `heading` block;
     - coverage regions match the frontmatter span plus the block spans exactly.
   - `LineIndex(raw)` with `line_of(byte_offset)`, `position(byte_offset) -> (line, column)` and `span(start, end) -> SourceSpan`. Lines are 1-based, columns are
     0-based Unicode code points; the position of `len(raw)` is `(line_count + 1, 0)` when
      the file ends with a newline, otherwise the last line and its length. Recognize
      LF/CRLF and lone CR consistently. For invalid UTF-8 use replacement characters
      only for display columns and retain exact byte offsets. This is the
     only helper allowed to construct spans so all modules agree on byte/line/column
     arithmetic.
   - `document_to_payload(document) -> dict[str, object]` returning only JSON primitives
     (no absolute paths, no decoded whole-file text).
2. Add `StructuredDocumentParser(Protocol)` to `ports.py`:
   ```python
   class StructuredDocumentParser(Protocol):
       def parse_document(self, path: VaultRelativePath, raw: bytes) -> Result[MarkdownDocument]: ...
   ```
   Keep `DocumentParser` unchanged. Add both to the parser-separation test.
3. Create `src/knot_base/adapters/markdown_parser.py` with the class
   `ObsidianMarkdownParser` implementing the protocol; Task 7–9 fill its internals. This
   task wires the skeleton and returns `err("UNAVAILABLE")` until populated.
4. Add `tests/unit/test_markdown_ir.py`:
   - kind mapping is total and covers every `IrBlockKind`;
   - invalid heading levels/table alignment/callout payload are rejected;
   - non-contiguous or overlapping coverage is rejected; zero-length spans rejected;
   - inline refs outside a block or heading outside a heading block are rejected;
   - `document_to_payload` sorts keys and contains no absolute path or raw body text;
   - all IR values are frozen (`FrozenInstanceError`).

### Required Interfaces and Contracts

- IR is derived data. It never contains a vault absolute path and never stores canonical
  identity as a structural key; `raw_hash` ties it to exact bytes.
- The IR may contain decoded heading text for anchors, but source preservation always
  uses spans, never the decoded text.
- Coverage is a partition: every byte in `[0, raw_size)` belongs to frontmatter or
  exactly one block. There are no gaps and no overlaps.
- `StructuredDocumentParser` has no writer, approval or filesystem capability.

### Requirement Evidence

- Original Request Required scope 2 (typed AST/IR with exact spans) and HHKR scope 2.
- v1-01 `structure.py` block-kind set and `SourceSpan` byte/line/column semantics.

### Error Handling and Logging

- Invalid IR construction raises `ValueError`. The parser returns `Err` for unreadable or
  over-limit input; per-element problems are diagnostics, not exceptions.
- No domain module logs or prints; decoded text never enters `DiagnosticSink`.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_markdown_ir.py tests/architecture/test_retrieval_boundaries.py`
- `.venv/bin/python -m mypy src/knot_base/domain/markdown.py src/knot_base/ports.py`

### Acceptance Criteria

- The IR rejects any non-partition coverage, unknown kind, invalid heading level or
  misplaced inline ref; payloads contain no host paths or whole-body text.
- Parser and retrieval interfaces remain separate and writer-free.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_markdown_ir.py tests/architecture/test_retrieval_boundaries.py`
- Expected: all pass; `git diff --check` is clean.

## Task 7: Implement the bounded frontmatter parser

### Intent

Extract UUID and common properties without a YAML dependency, without resolving active
constructs and without rewriting a single frontmatter byte.

### Implementation Steps

1. Create `src/knot_base/domain/frontmatter.py`:
   - `parse_frontmatter(raw: bytes) -> FrontmatterParseResult(frontmatter, body_start,
     diagnostics)` with no I/O.
   - Detection: optional UTF-8 BOM `\xef\xbb\xbf`; the first line after the BOM must be
     exactly `---` (LF or CRLF). A closing line `---` or `...` ends the block. Leading
     blank lines before `---` mean no frontmatter. If no closing delimiter appears within
      `MAX_FRONTMATTER_BYTES`, stop property parsing. A delimiter-only scan within the
      already bounded note locates the end of an oversized region; no closing delimiter
      means a malformed opaque region through EOF. Emit a span diagnostic. Neither case
      exposes frontmatter bytes to Markdown reference recognition.
   - `body_start` is the byte offset immediately after the closing delimiter's line
     ending. `Frontmatter.span` covers `[0, body_start)` including delimiters and any BOM.
   - YAML subset (top-level mapping only):
     - comments (`#` outside quotes), blank lines;
     - plain scalars, single-quoted scalars with `''` escaping, double-quoted scalars
       with `\\`, `\"`, `\n`, `\r`, `\t`, `\uXXXX`, `\xXX`;
     - booleans, `null`/`~`, numbers and dates retained as raw scalar strings;
     - block sequences (`- item` indented under a key), including quoted items;
     - flow sequences `[a, b, "c"]`; nested flow maps are `unsupported`;
     - literal/folded block scalars (`|`, `>`, with chomping indicators) captured as one
       raw `block_scalar` entry without folding;
     - nested block mappings: record `kind="mapping"` with the immediate child keys and
       raw span; do not interpret deeper values.
   - Active or ambiguous constructs (`&anchor`, `*alias`, `!tag`, merge keys `<<`,
     directives) make the whole frontmatter `status="unparseable"` with a
     `frontmatter_unparseable` diagnostic and no `id_value`. The raw span is preserved.
   - Duplicate top-level keys: emit `frontmatter_duplicate_key`; if the duplicated key is
     `id`, set `status="unparseable"` and no `id_value`.
   - Interpret only lowercase `id`, `title`, `aliases`, `tags`. `ID` is a different key.
   - Every entry's `span` is the exact `[start_byte, end_byte)` of its key/value lines
     (including continuation/block-scalar lines), so a later migration can locate the
      `id` property without re-parsing YAML. Store exact value-token offsets separately
      from the line range, with quoting and an explicit insertion offset for absent `id`.
2. Create `src/knot_base/domain/frontmatter_edit.py` (pure): `locate_id_property(frontmatter)
   -> IdPropertyLocation | None` returning the key span, value span and whether the value
   is quoted. It does not construct replacement bytes; Task 15 stores the location in
   drafts and v1-05 builds the ChangeSet.
3. Add `tests/unit/test_frontmatter.py`:
   - single/double quotes, escapes, Cyrillic and emoji values, `Ω`;
   - block and flow aliases/tags, comments and blank lines;
   - literal/folded block scalars preserve exact span content;
   - CRLF and BOM handling; `body_start` exactly after the closing delimiter;
    - missing closing delimiter, over-limit frontmatter with a valid body after its
      delimiter, invalid UTF-8, and fake links in malformed YAML that remain inert;
   - anchors/aliases/tags/merge keys are rejected with no `id_value`;
   - duplicate `id` is unparseable; duplicate `tags` is reported but `id` still parses;
   - `locate_id_property` returns spans whose slices equal the original bytes;
   - no function mutates or re-encodes the input.

### Required Interfaces and Contracts

- Frontmatter parsing never executes, resolves or expands YAML; it only classifies.
- Unknown properties are preserved as entries, not dropped. The `raw_span` remains the
  recovery path for anything the subset cannot represent.
- `id_value` is the decoded scalar, but identity validation is Task 15's job.

### Requirement Evidence

- Original Request Required scope 2 and 4; Acceptance criteria 2/3.
- `docs/threat-model.md` T1: safe YAML loader, no arbitrary tags/aliases, bounded input.

### Error Handling and Logging

- Malformed/oversized/active frontmatter yields status + diagnostics and preserves bytes;
  it does not abort the note scan.
- No raw value or source line is logged; diagnostics carry the property key only as a
  bounded `subject_ref` when safe (`id`, `tags`).

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_frontmatter.py`
- `.venv/bin/python -m mypy src/knot_base/domain/frontmatter.py src/knot_base/domain/frontmatter_edit.py`

### Acceptance Criteria

- Valid frontmatter yields exact entry spans and an `id_value`; unsupported YAML is
  reported without losing bytes; duplicate `id` is ambiguous and unparseable.
- CRLF/BOM inputs keep `body_start` and span arithmetic exact.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_frontmatter.py`
- Expected: all pass; every `entry.span` slice decodes to the original text in tests.

## Task 8: Implement the block scanner

### Intent

Recognize Obsidian block structures deterministically and partition the body bytes into
non-overlapping spans, including rich constructs that later must not be split.

### Implementation Steps

1. Create `src/knot_base/domain/markdown_scanner.py`:
   - `scan_blocks(raw: bytes, body_start: int) -> BlockScanResult(blocks, headings,
     block_anchors, diagnostics, limit_reached)`.
   - Build a line index over bytes: `Line(start_byte, end_byte, text_start, text_end)`
     where `end_byte` includes `\n`/`\r\n` and `text_end` excludes the line ending.
     Decode `text` as strict UTF-8; on failure emit `invalid_utf8_content` and treat the
     line as opaque `raw` content without decoding.
   - Maintain `cursor` and `pending_start`; the first block starts at `body_start` and
     each next block starts at the previous block's `end_byte`, so coverage is total.
     Blank lines are attached to the following block; trailing blank lines become one
     final `raw` block. If `body_start == len(raw)`, return no blocks.
   - Recognition order at each non-blank line (allow 0–3 leading spaces):
     1. fenced code (` ``` ` or `~~~`, >= 3 chars, same-char close >= opening length);
        info token `mermaid` → `diagram`, `math|latex|tex` → `formula`, else `code`;
        unclosed fence runs to EOF with `unclosed_fence`;
     2. indented code (4 spaces) outside a list context → `code`;
     3. block math (`$$` at line start) until a closing `$$` line; unclosed →
         `unclosed_math` and EOF; recognize a complete single-line display formula as one block;
     4. ATX heading (`#{1,6}` + space/EOL) → `heading`, level, text without closing
        hashes, GitHub-style anchor; heading text may end with a block id;
     5. setext heading: a single-line paragraph followed by `===`/`---` underline →
        `heading` level 1/2 with `setext=True`;
     6. GFM table: header row with an unescaped `|`, next line a valid delimiter row
        (`:?-{3,}:?` per cell). Split rows with a helper that respects backslash escapes
        and backtick code spans; store `table_alignments`. Continue body rows until a
        blank line or a line that is not a table row. Escaped pipes and numeric cell text
        are never normalized;
     7. blockquote/callout: consecutive lines starting with `>` (or lazy continuation
        inside the quote); first content matching `[!type]` with a known type
        (`note,tip,info,warning,success,question,failure,danger,bug,example,quote`) →
        `callout`, else `quote`;
     8. list: marker `[-+*]` or `\d{1,9}[.)]` + space; gather items of the same family,
        including nested/continuation lines indented at least to the marker column; stop
        at a blank line followed by non-indented content or a new block starter;
     9. HTML comment `<!--` until `-->`; unclosed → EOF with `raw` and
        `unclosed_html_comment` diagnostic;
     10. footnote definition `[^\w-]+:` → `footnote`; continuation lines indented;
     11. image/embed-only paragraph (`![[...]]` or `![...](...)` alone) → `image` or
         `attachment` (extension-based; final classification in Task 9);
     12. thematic break (`***`, `---`, `___`) → `thematic_break`;
     13. otherwise paragraph until blank line or a starter above.
   - Block IDs: a line ending with whitespace + `^[A-Za-z0-9-]{1,64}` attaches a
     `BlockAnchor` to the containing block; duplicate ids emit `duplicate_block_id`
     (add the code) and both anchors are kept for diagnostics, but only the first is
     used for resolution. The ID text is not removed from source.
   - Headings: compute anchor with the documented slug rule (lowercase, strip inline
     Markdown markers, keep Unicode letters/digits, spaces → `-`, collapse repeats,
     disambiguate duplicates with `-1`, `-2`); record duplicates with
     `duplicate_heading` warning. An empty/whitespace-only heading emits
     `empty_heading_text` and keeps `text=""` in the IR; Task 10 substitutes a stable
     derived path component. Do not infer headings from content.
    - Reserve one opaque tail region when the block-count cap is reached; emit
      `parse_limit_reached` and keep the partition. `MAX_BLOCK_BYTES` governs structural
      segmentation in Task 10; a large protected block retains its kind and full span.
      Skip inline scanning for opaque tails, oversized protected blocks, and code,
      diagram, formula and HTML-comment spans.
2. Add `tests/unit/test_block_scanner.py` using the rich fixture and targeted strings:
   - ATX/setext headings, nested levels, closing hashes, duplicate headings and anchors;
   - fenced code with ` ``` ` and `~~~`, Mermaid/diagram, math fence, unclosed fence;
   - block and inline formulas; `$$` not inside code;
   - GFM tables with alignment, escaped `\|`, pipes inside backticks, numeric cells and
     an unterminated table;
   - callouts with titles and nested quote lines; ordinary quotes;
   - ordered/unordered/nested lists with continuation paragraphs;
   - HTML comments, footnote definitions, block IDs, thematic breaks;
   - coverage partition: first span starts at `body_start`, each next starts at the
     previous end, last ends at `len(raw)`;
   - no block boundary splits a UTF-8 code point; CRLF bytes stay exact;
   - limit case returns `limit_reached` and a final raw block.
3. Add `tests/property/test_markdown_spans.py`:
   - generate constrained Markdown-ish text (ASCII + Cyrillic + emoji + `\n`/`\r\n`);
   - assert partition, monotonic spans, in-bounds byte offsets, valid UTF-8 decode at
     every span boundary for body text, and identical `document_to_payload` across two
     parses;
   - `max_examples=50` under the registered deterministic profile.

### Required Interfaces and Contracts

- The scanner never rewrites source: headings keep closing hashes in the span, tables
  keep escapes/alignment text, code keeps info strings, callouts keep markers.
- Every block kind is a member of `IrBlockKind`; mapping to structural kinds happens in
  Task 10.
- Block boundaries never split tables, fenced code, formulas, images or a single
  list/callout construct.

### Requirement Evidence

- Original Request Required scope 2 and 8; HHKR scope 2/3/7.
- `tests/fixtures/vault/Atlas.md` and `Topics/Measurements.md` rich-element coverage.

### Error Handling and Logging

- Unclosed fences/math/comments and unreadable lines are diagnostics with exact spans;
  the scan still produces a total partition.
- No source line is logged. `DiagnosticBag` caps at `MAX_DIAGNOSTICS_PER_RUN`.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_block_scanner.py tests/property/test_markdown_spans.py`

### Acceptance Criteria

- The rich fixture yields every expected block type, exact spans and a 100% coverage
  partition; malformed constructs are reported without data loss.
- Property tests cannot find a span outside the file, a gap, an overlap or nondeterminism.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_block_scanner.py tests/property/test_markdown_spans.py`
- Expected: all pass under the deterministic Hypothesis profile.

## Task 9: Extract inline references and source coverage

### Intent

Find links, embeds, citations, footnotes and inline math without mistaking code or HTML
comments for live syntax, and finish the IR's loss/coverage report.

### Implementation Steps

1. Create `src/knot_base/domain/inline.py`:
   - `scan_inline_refs(raw: bytes, blocks: tuple[MarkdownBlock, ...]) -> InlineScanResult`
     with per-block refs and diagnostics.
   - Build a mask per block for: fenced/indented code blocks (whole span), inline code
     spans (backtick runs of equal length), HTML comments, and block/inline math. Masked
     bytes are not scanned for links. Inline math inside ordinary paragraphs is recorded
     as `math_inline`; block `$$` is a `formula` block and is not inline-scanned.
   - Wikilinks: `[[target]]`, `[[target|alias]]`, `[[target#heading]]`,
     `[[target#^block]]`; embeds `![[...]]`. Split on the first unescaped `|`, then the
      first unescaped `#`; cap target length at `MAX_LINK_TARGET_CHARS`. An empty path
      with a nonempty heading or block anchor is a self-reference; wholly empty targets
      emit `empty_link_target`. An unclosed target consumes to line end with a diagnostic.
   - Markdown links/images: `[text](destination "title")` and `![alt](src)`, with
     balanced brackets and parenthesized destinations; escaped `\[`/`\]`/`\(`/`\)` are
     literal; autolinks `<scheme:...>`; no bare-URL linkification.
   - Citations: bracket groups `[@key]`, `[@key, p. 12]`, `[@a; @b]` in prose (not in
     code/math/links); record key and optional locator span. Citation text remains in
     the paragraph block.
   - Footnote references `[^label]` outside definitions.
   - Upgrade block kinds when the entire non-whitespace content is exactly one ref:
     embed of a known image extension → `image`; embed of another attachment →
     `attachment`; single wikilink → `link`; single citation group → `citation`.
     Otherwise keep `paragraph`.
   - Emit diagnostics: `malformed_embed`, `nested_link_ignored`,
     `link_target_too_long`, `empty_link_target`, `unclosed_wikilink`.
2. Build `CoverageReport` in `adapters/markdown_parser.py`:
   - regions = frontmatter span (if any) + every block span, contiguous;
   - `exempt_spans` = code/HTML/math spans that were intentionally not link-scanned;
   - `unmapped_spans = ()` for native Markdown;
   - `covered_bytes == len(raw)`; assert in tests.
3. Add `tests/unit/test_inline_refs.py`:
   - wikilinks with aliases/headings/block refs, embeds, Markdown images/links, titles,
     escaped brackets and parentheses, autolinks;
   - citations with one/multiple keys and locators; footnote refs;
   - `[[Not/A/Link]]` inside fenced code and inline code is **not** a link (use the
     existing fixture evidence);
   - HTML comments and math hide link-looking text;
   - block kind upgrades for image/attachment/link/citation-only paragraphs;
   - malformed/empty/oversized targets produce diagnostics with exact spans;
   - inline refs are sorted and confined to their block; coverage partition holds.
4. Extend `tests/architecture/test_retrieval_boundaries.py`:
   - add `markdown.py`, `frontmatter.py`, `frontmatter_edit.py`, `markdown_scanner.py`,
     `inline.py` to `NEW_DOMAIN_MODULES`;
   - add `StructuredDocumentParser` to the writer-capability and parser/retrieval checks.

### Required Interfaces and Contracts

- Links inside code, HTML comments and math are data, not links. This is a security and
  correctness invariant, not a heuristic.
- Inline scanning never executes, fetches or resolves anything; resolution is Task 13.
- The coverage report distinguishes *covered bytes* from *intentionally exempt spans*
  (code/math/HTML) so "unmapped" is meaningful for importers later.

### Requirement Evidence

- Original Request Required scope 2/3/8; Acceptance criteria 2/4.
- `docs/threat-model.md` T1 (no active content), T9 (no source text in logs).

### Error Handling and Logging

- Malformed inline syntax yields diagnostics and a bounded span; the block remains.
- No link target is logged; diagnostics use `subject_ref` only within the local report.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_inline_refs.py tests/property/test_markdown_spans.py`
- `.venv/bin/python -m mypy src/knot_base/domain/inline.py src/knot_base/adapters/markdown_parser.py`

### Acceptance Criteria

- The Atlas fixture produces the expected wikilink/embed/citation/math refs while the
  code-fenced fake link stays inert.
- Coverage is 100% and exempt spans are inside their containing blocks.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_inline_refs.py tests/property/test_markdown_spans.py`
- Expected: all pass; the fixture vault is unchanged.

## Phase Scope and Offline Demonstration

- **In scope:** IR values, bounded frontmatter subset, block/inline scanners, coverage and
  parser adapter skeleton.
- **Out of scope:** `DocumentTree`, manifests, link resolution, identity, source import,
  rendering/rewriting Markdown.
- **Licensing:** no YAML/Markdown/HTML library is adopted; the parser is in-repository
  stdlib code.
- **Small offline demonstration:** parse `tests/fixtures/vault/Atlas.md` and print the
  block kinds, coverage total and inline-ref counts; assert the span slices concatenate
  back to the original body bytes. No network.

## Phase Performance and Security Boundaries

- Scanning is linear in bytes and lines: one line index, one block pass, one inline pass
  per block; memory is O(source size + blocks + refs), bounded by `MAX_NOTE_BYTES`,
  `MAX_BLOCKS_PER_NOTE` and `MAX_INLINE_REFS_PER_BLOCK`.
- Frontmatter parsing is capped at `MAX_FRONTMATTER_BYTES`; YAML anchors, aliases, tags,
  merge keys and entities are never resolved, and no HTML/XML parser is used.
- Links inside code, HTML comments and math are never treated as live syntax; source text
  never enters logs or exceptions.

## Phase Risks and Mitigations

- Risk: a hand-written YAML subset misinterprets a construct and loses `id`.
  Mitigation: unsupported constructs become `unparseable`, raw spans are preserved, and
  only lowercase `id` is interpreted; tests cover aliases/tags/merge keys.
- Risk: block recognition drifts from Obsidian/CommonMark on edge cases.
  Mitigation: fixtures derived from real Obsidian syntax, explicit precedence order,
  total coverage and property tests; unsupported syntax degrades to `raw`.
- Risk: inline scanning sees code as links.
  Mitigation: masking happens before scanning and the existing fixture has a fake link
  inside a fence.
- Risk: coverage is claimed but spans overlap.
  Mitigation: `CoverageReport` rejects overlap/gaps at construction; property tests.

## Phase Completion Checklist

- `MarkdownDocument` validates span/coverage invariants and maps every IR kind.
- Frontmatter parsing is bounded, non-resolving and byte-preserving.
- Block and inline scanners cover every required rich element without normalization.
- The bilingual fixture later added in Task 24 can be parsed without IR changes.
- `index.md` task checkboxes are updated immediately after verified completion.
