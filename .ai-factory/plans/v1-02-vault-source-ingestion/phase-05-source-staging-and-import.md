# Phase 5: Source staging and import adapters

Plan: [index.md](index.md)
Tasks: 16–18
Depends on: Phase 2 / Tasks 6–9; Phase 3 / Task 12

## Objective

Stage explicitly selected local sources as immutable content-addressed blobs under XDG,
import Markdown/HTML/text into the same loss-aware IR with coverage diagnostics, and
refuse PDF/DOCX unless a separate OSI-license and fidelity gate passes. No network, no
code execution, no canonical vault write.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/ports.py` | `SourceStore.read/stage_local` | Existing source seam to implement; no writer capability. |
| `src/knot_base/domain/records.py` | `SourceRef`, `BlobRef`, `ParsedDocument`, `Block` | Existing source identity/evidence values; reuse `SourceRef`. |
| `src/knot_base/domain/identity.py` | `SourceId`, `ContentHash`, `VaultRelativePath` | Stable source namespace; hashes; safe relative names. |
| `src/knot_base/adapters/derived_store.py` | `DerivedStore` from Task 12 | Atomic XDG writes; needs a binary blob API. |
| `src/knot_base/domain/markdown.py` | `MarkdownDocument`, `CoverageReport`, `document_to_payload` | Importers must emit the same IR and coverage contract. |
| `src/knot_base/adapters/markdown_parser.py` | `ObsidianMarkdownParser` | Markdown import path. |
| `src/knot_base/runtime/safe_read.py` | `read_regular`, `hash_regular` | Never read a source by an unchecked path; CLI reads a named file with size checks. |
| `docs/vault-format.md` | Staged input is XDG, not canonical | Source staging must stay out of Git. |
| `docs/threat-model.md` | T1/T10/T12 | Inert HTML, no remote fetch, bounded sizes. |
| `pyproject.toml` | `dependencies = []` | No new runtime dependency without the dependency gate. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/markdown.py` | modify | Add `build_raw_document` for text import; no Markdown interpretation. |
| `src/knot_base/domain/sources.py` | create | Media types, source manifest, import coverage/result values, media/text validation helpers. |
| `src/knot_base/ports.py` | modify | Add `SourceImporter`; no writer capability. |
| `src/knot_base/adapters/derived_store.py` | modify | Add atomic `write_bytes`/`read_bytes` for content-addressed blobs. |
| `src/knot_base/adapters/source_store.py` | create | Local content-addressed `SourceStore`. |
| `src/knot_base/adapters/importers.py` | create | Markdown/HTML/text importers and the PDF/DOCX refusal adapter. |
| `src/knot_base/application/source_import.py` | create | Orchestrate stage → verify → import → coverage; no canonical writes. |
| `docs/source-adapter-qualification.md` | create | Docling/MarkItDown license, dependency and fidelity gate record. |
| `docs/dependencies.md` | modify | State that no source-parser dependency is admitted unless the gate passes. |
| `tests/unit/test_source_store.py` | create | Idempotency, hash verification, path/media/size safety. |
| `tests/unit/test_importers.py` | create | HTML/text/Markdown fidelity, active-content dropping, no fetch. |
| `tests/unit/test_pdf_docx_gate.py` | create | Explicit refusal by default and gate-record consistency. |
| `tests/integration/test_source_import_cli.py` | create | CLI staging/import behavior (CLI in Task 22). |

## Task 16: Implement the local source store

### Intent

Make "source" a real, immutable, content-addressed object under XDG so parsing and later
compilation can cite exact bytes even after the user edits the original file.

### Implementation Steps

1. Create `src/knot_base/domain/sources.py`:
   - `SOURCE_MANIFEST_SCHEMA_VERSION = 1`, `SOURCE_IMPORTER_VERSION = "source-import-v1"`.
   - `SourceMediaType = Literal["text/markdown", "text/html", "text/plain",
     "application/pdf",
     "application/vnd.openxmlformats-officedocument.wordprocessingml.document"]`.
   - `MEDIA_SLUGS = {"text/markdown": "md", "text/html": "html", "text/plain": "txt",
     "application/pdf": "pdf", "application/vnd...": "docx"}`.
    - `SourceManifest(schema_version, source_id, content_hash, media_type, size)`;
      validate schema, exact lowercase SHA-256, nonnegative size and known media type.
      `SourceStore.stage_local(content, media_type)` and `SourceRef` stay unchanged.
      A single safe original name is optional request/display metadata; it never
      changes a content-keyed record or appears in its keys.
   - `source_id_for(content_hash, media_type) -> SourceId` = `src-<64hex>-<slug>`.
   - `validate_source_bytes(raw, media_type) -> Result[None]`:
     - size `<= MAX_SOURCE_BYTES`;
     - text/markdown/html must be strict UTF-8, contain no NUL and no disallowed control
       characters (allow `\t`, `\n`, `\r`); markdown may start with a BOM;
     - PDF must start with `%PDF-`; DOCX must be a ZIP whose first local header is
       `PK\x03\x04` (full DOCX validation is Task 18's gate; this only prevents obvious
       mislabeling);
     - unsupported media type → `Err("INVALID_ARGUMENT")` or
       `Err("UNAVAILABLE")` for known-but-unsupported (pdf/docx before Task 18).
   - `sniff_media_type(raw, declared: SourceMediaType | None) -> Result[SourceMediaType]`:
     PDF/PNG/JPEG/GIF/WebP/ZIP magic checks; if a declared text type contains binary
     markers, reject; never guess HTML semantics from bytes.
2. Extend `src/knot_base/adapters/derived_store.py`:
   - `write_bytes(key, content) -> Result[None]` and `read_bytes(key, limit) ->
     Result[bytes | None]` using the same key/path validation, `O_NOFOLLOW`, `0o600`,
     temp+fsync+replace and size limit as `write_json`.
   - Reject `content` over `MAX_SOURCE_BYTES`/`MAX_MANIFEST_JSON_BYTES` as appropriate.
3. Create `src/knot_base/adapters/source_store.py` implementing `SourceStore`:
    - `LocalSourceStore(store: DerivedStore)` receives the XDG data store from bootstrap.
   - `stage_local(content: bytes, media_type: str) -> Result[SourceRef]`:
     validate media type/bytes; hash; key `sources/blobs/<sha256>` and
     `sources/meta/<sha256>-<slug>`; if blob exists, verify size/hash and return the
     existing ref (idempotent); if metadata is missing, rewrite it; never overwrite a
     different blob at the same hash (would indicate corruption).
   - `read(ref: SourceRef, limit: int) -> Result[bytes]`: validate limit, read metadata,
     verify `content_hash`/size, stream-verify the hash before returning; mismatches →
     `IO_FAILURE`. `ref.media_type` must match the manifest; otherwise `INVALID_ARGUMENT`.
    - Validate ref ID, size, media type and hash against the manifest before returning
      data. Do not add the selected path or basename to immutable blob metadata.
4. Create `src/knot_base/application/source_import.py` (staging half):
   - `stage_source(store: SourceStore, content: bytes, media_type: str) -> Result[SourceRef]`
     plus `source_manifest_to_public`.
5. Add `tests/unit/test_source_store.py`:
   - stage twice → same `SourceId`, one blob, no duplicate metadata;
   - same bytes with a different media type → distinct `SourceId`/manifest, shared blob;
   - read returns exact bytes; a tampered blob returns `IO_FAILURE`;
   - oversized content, NUL in text, invalid UTF-8, mislabeled PDF and unsupported type
     are rejected;
    - same bytes/type under two original names still give the same identity/metadata;
    - keys cannot escape XDG; bootstrap rejects a configured data root inside the vault;
   - concurrent stage of the same bytes is idempotent;
   - no file appears under the vault fixture.

### Required Interfaces and Contracts

- Source bytes are immutable and content-addressed; the original file path is not part
  of identity.
- `SourceRef.id` is a separate namespace from `NoteId` and `StructuralNodeId`; it is
  never written into Markdown.
- Staging is local and explicit; it never fetches, converts or parses.

### Requirement Evidence

- Original Request Required scope 5/6; project "staged input under XDG" rule.
- `docs/vault-format.md` "What is not canonical".

### Error Handling and Logging

- `INVALID_ARGUMENT` for bad size/type/bytes; `UNAVAILABLE` for PDF/DOCX before the gate;
  `IO_FAILURE` for hash/metadata mismatch. No source bytes or original paths are logged.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_source_store.py`
- `.venv/bin/python -m mypy src/knot_base/domain/sources.py src/knot_base/adapters/source_store.py`

### Acceptance Criteria

- Staging is idempotent, hash-verified, path-safe and invisible to the vault.
- Mislabeled or unsupported sources are refused before any blob is written.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_source_store.py`
- Expected: all pass; the XDG test root contains exactly one blob for a repeated stage.

## Task 17: Implement Markdown HTML and text import

### Intent

Provide a minimal inert import path for the formats in scope, with explicit coverage and
diagnostics instead of silent lossy conversion.

### Implementation Steps

1. Extend `src/knot_base/domain/sources.py`:
   - `ImportCoverage(input_bytes, converted_bytes, mapped_input_spans,
     unmapped_input_spans, element_counts)` with `__post_init__`: all byte counts
     nonnegative; mapped/unmapped spans are sorted, non-overlapping and in bounds of the
     **input**; their union covers `[0, input_bytes)` exactly, so loss is explicit rather
     than "mapped bytes <= input"; `converted_bytes` is the produced Markdown length (it
     may exceed the input length) and is informational, not a coverage denominator;
      `element_counts` keys are known element names. Add mappings from represented input
      spans to output byte spans and IR block ordinals where emitted. Give structural
      syntax/layout with no direct output an explicit disposition; do not count it as
      unsupported material. Mappings allow multiple input tokens to point to one output
      element without violating the input partition.
   - `ImportedSource(source_ref, document: MarkdownDocument, coverage: ImportCoverage,
     diagnostics)`.
   - `SOURCE_STRUCTURE_SCHEMA_VERSION = 1` and
     `SourceStructureManifest(schema_version, source_id, content_hash, media_type,
      importer_version, parser_version, block_count, heading_count, coverage, diagnostics,
     manifest_digest)`: the source-namespace analogue of `NoteStructureManifest` (no
     `NoteId`, no `DocumentTree`). `build_source_manifest(imported) -> ...` hashes the
     canonical payload; `source_manifest_key(source_id, content_hash) -> CacheKey` scopes
      it under the derived store with importer/parser versions in the key. The original
      staged bytes and mapping allow recovery; converted bytes are either stored
      content-addressed or regenerated and verified against their recorded hash.
   - `UnsupportedImport(reason_code, detail_code)` value for refusals.
2. Add `SourceImporter(Protocol)` to `ports.py`:
   ```python
   class SourceImporter(Protocol):
       def import_source(self, ref: SourceRef, raw: bytes) -> Result[ImportedSource]: ...
   ```
   No writer/approval capability; add it to architecture separation tests.
3. Create `src/knot_base/adapters/importers.py`:
    - `MarkdownImporter(parser: StructuredDocumentParser)`: verify media type and
      parse using a stable source-ID-derived diagnostic label, not the user filename.
      Map each parsed region to the same input span; report opaque parser regions as
      unmapped for semantic recognition even though their bytes remain recoverable.
    - `TextImporter`: cover nonempty input with one `raw` block (empty input has no
      blocks), preserve bytes exactly and never interpret `#`/`[[...]]` as Markdown.
      Use the shared `build_raw_document(raw, path)` helper in `domain/markdown.py`.
   - `HtmlImporter`: subclass `html.parser.HTMLParser` with `convert_charrefs=True`:
     - allowed tags map to Markdown: `h1..h6` → ATX headings, `p` → paragraphs, `br` →
       newline, `ul/ol/li` → list markers, `blockquote` → `> `, `pre/code` → fenced code,
       `table/thead/tbody/tr/th/td` → GFM table rows, `strong/em` → `**`/`*`,
       `a` → `[text](href)` (href inert text), `img` → `![alt](src)` (never fetched),
       `hr` → `---`.
      - Drop active elements and attributes with `active_content_dropped` and exact
        spans. Handle HTML void elements separately so a void tag such as `input`
        cannot suppress all subsequent text. Do not resolve entities beyond
        `html.parser` defaults. Escape emitted Markdown syntax and destinations so
        conversion cannot accidentally create a different link or a live HTML element.
     - Unsupported tags: emit their text content and `import_coverage_gap` with the tag
       name and source span; count them in `element_counts` and in `unmapped_input_spans`.
      - Use a byte index compatible with `HTMLParser.getpos()` to track token starts;
        use original token extents, rather than decoded callback text lengths, for end
        offsets. Cover entities, void tags and malformed EOF in the input partition.
        Cap original input at `MAX_SOURCE_BYTES` and Markdown fed to the parser at
        `MAX_NOTE_BYTES`; reject oversized Markdown input before staging as well.
     - Never call `urllib`, `requests`, `socket`, `subprocess` or `open` on a referenced
       URL/path; all destinations remain inert strings.
     - After conversion, run the Markdown parser on the produced bytes to get the IR.
       Build `ImportCoverage` over the **HTML input** offsets: every input span is either
       represented in the converted Markdown (`mapped_input_spans`) or explicitly
       dropped/unsupported (`unmapped_input_spans`); `converted_bytes` records the output
       size. The parsed Markdown's own `CoverageReport` covers the converted bytes.
   - `UnsupportedDocumentImporter`: returns `err("UNAVAILABLE")` with diagnostic
     `unsupported_media_type` for PDF/DOCX unless Task 18 installs a qualified adapter.
   - `ImporterRegistry`: maps media type → importer; `import_source` verifies the source
     hash matches `raw` before parsing.
4. Create `src/knot_base/application/source_import.py` (import half):
    - Share validation, media selection, source-ref construction and importer invocation
      across dry-run and persisted import. For a file input, finish bounded conversion
      and validation before writing anything. Dry-run returns that in-memory result;
      persisted import stages the exact verified original, then publishes the versioned
      source manifest. If publication is interrupted, the staged object remains
      addressable and retry completes it without a duplicate. Existing staged objects
      are read through `SourceStore.read` and verified before conversion.
5. Add `tests/unit/test_importers.py`:
   - Markdown import produces the same IR as direct parsing and a deterministic
     `SourceStructureManifest` whose digest is stable across re-imports;
   - text import yields one raw block with exact bytes and no headings/links;
   - HTML with headings/lists/table/code/link/image converts; text and numeric cells are
     preserved;
   - script/style/iframe/remote image/object are dropped or inert with
     `active_content_dropped`; a socket spy proves no network call;
   - `src="../../etc/passwd"` never causes a read; the destination remains inert text;
   - malformed/unclosed HTML is tolerated with coverage gaps, not a crash;
    - unsupported tags/attributes produce `import_coverage_gap` with exact spans;
      combine Unicode, entities, CRLF and dropped content and verify output mappings;
    - test empty text and Markdown/converted-HTML size thresholds in both write modes;
   - hash mismatch between `SourceRef` and bytes returns `IO_FAILURE`;
   - `dry_run` leaves no new XDG file; a non-dry-run import writes exactly one source
     manifest keyed by `(source_id, content_hash)`;
6. Add `tests/integration/test_source_import_cli.py` scaffolding for Task 22:
   - stage a Markdown/HTML/text fixture, import, assert JSON counts/coverage and that the
     vault and original file are unchanged.

### Required Interfaces and Contracts

- Import is a one-way, inert transformation into staged/derived data. It never writes
  the source file, the vault or a canonical note. HTML `<img src>`/`<a href>` values are
  retained as inert strings; v1-02 does not acquire external assets. Vault attachments
  are already content-hashed by the inventory/asset report (Tasks 3 and 14).
- HTML active content is removed with diagnostics; unsupported content is counted as
  unmapped, not silently discarded.
- Text import does not apply Markdown semantics; Markdown import is the only path that
  produces rich IR.
- No new dependency and no network path is introduced.

### Requirement Evidence

- Original Request Required scope 6 (Markdown/HTML/text limited implementation; explicit
  errors; asset checks) and 8 (unmapped content with exact locations).
- `docs/threat-model.md` T1/T10/T12.

### Error Handling and Logging

- `UNAVAILABLE` for unqualified PDF/DOCX; `INVALID_ARGUMENT` for invalid media/size;
  `IO_FAILURE` for a read or stored hash mismatch. HTML drops are diagnostics.
- No source text, URL, path or converted Markdown is logged.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_importers.py tests/integration/test_source_import_cli.py`
- `.venv/bin/python -m mypy src/knot_base/adapters/importers.py src/knot_base/application/source_import.py`

### Acceptance Criteria

- Markdown/HTML/text imports succeed offline with exact source hashes and explicit
  coverage; active content is removed and never fetched.
- Unsupported binaries return an explicit error, never a partial document.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_importers.py`
- Expected: all pass; a socket monkeypatch records zero calls.

## Task 18: Gate optional PDF and DOCX adapters

### Intent

Decide, with evidence, whether Docling or MarkItDown can be admitted. Default to refusal;
do not add a dependency or a lossy converter just to claim format support.

### Implementation Steps

1. Create `docs/source-adapter-qualification.md` with a candidate table:
   - `Docling` and `MarkItDown`: upstream license, SPDX id, transitive dependency count,
     native/system requirements, Python support, model downloads, network needs, output
     formats, table/image/formula fidelity, resource cost, maintenance evidence.
   - Fixture plan: synthetic one-page PDF and DOCX containing a heading, a numeric table,
     an image and a formula; expected element/coverage assertions.
   - Decision gate (all required for ADOPT):
     1. every transitive component is OSI-approved and hash-pinned in the dependency
        ledger;
     2. the adapter runs offline for the fixture with no model/service download;
     3. fidelity test preserves heading order, table cell values, image reference and
        formula text, with explicit locators and coverage;
     4. no executable content or network capability is reachable from the import path;
     5. the wheelhouse and installed gate can be produced by the operator.
   - Final line: `Decision: ADOPT <name>` or `Decision: DEFER`.
2. Verify Task 17's `UnsupportedDocumentImporter` is the default for each unqualified
   format and returns `err("UNAVAILABLE")` before staging or producing Markdown.
3. If and only if the gate passes **and** the operator wheelhouse is available:
   - add the adapter behind an optional extra, update `pyproject.toml`,
     `requirements/locks/...`, `requirements/licensing/...` and `docs/dependencies.md`;
   - implement `PdfImporter`/`DocxImporter` with page/paragraph locators, `ImportCoverage`,
     asset hashes and the same `SourceImporter` contract;
   - add fidelity tests using the synthetic fixtures.
   If the gate cannot be satisfied offline, keep `DEFER`, add no dependency and record the
   refusal path as the deliverable.
4. Add `tests/unit/test_pdf_docx_gate.py`:
   - PDF/DOCX stage/import returns `UNAVAILABLE` while the decision is `DEFER`;
   - no partial `MarkdownDocument`/Markdown file is produced;
   - the qualification document has exactly one `Decision:` line and it matches the
     registry behavior;
   - no network/socket call is attempted;
   - if `Decision: ADOPT`, the corresponding adapter tests exist and the dependency
     ledger gate is referenced.
5. Update `docs/dependencies.md` with: "No source-parser dependency is admitted by
   v1-02 unless `docs/source-adapter-qualification.md` records `Decision: ADOPT` and the
   exact artifact gate passes."

### Required Interfaces and Contracts

- PDF/DOCX is an optional document parser, never a PageIndex/index requirement and never a
  SaaS call.
- A refusal is a successful, explicit outcome; a lossy or partial conversion is not.
- Adopting a candidate requires the same license/hash/offline evidence as any other
  dependency; this plan does not assume approval.

### Requirement Evidence

- Original Request Required scope 6; Acceptance criteria 4; project OSI-only policy.
- `docs/dependencies.md` and v1-01 Task 2 admission gate.

### Error Handling and Logging

- Refusal uses `UNAVAILABLE` and a fixed public message; no candidate stack trace, model
  name or file path is logged.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_pdf_docx_gate.py`
- `.venv/bin/python -m pytest -q tests/unit/test_importers.py`

### Acceptance Criteria

- The repository has an explicit, evidence-backed decision; the default behavior is a
  clean refusal with no partial output and no new dependency.
- The decision line and runtime behavior cannot disagree.

### Verification

- `grep -n "^Decision:" docs/source-adapter-qualification.md`
- `.venv/bin/python -m pytest -q tests/unit/test_pdf_docx_gate.py`
- Expected: one decision line; tests pass for the recorded decision.

## Phase Scope and Offline Demonstration

- **In scope:** content-addressed source staging, Markdown/HTML/text import, source
  structure manifests, PDF/DOCX qualification decision/refusal.
- **Out of scope:** external asset acquisition, OCR, model-based conversion, graph
  extraction, canonical notes, PageIndex.
- **Licensing:** no source-parser dependency is added unless the qualification gate and
  dependency ledger pass; the default path uses stdlib only.
- **Small offline demonstration:** stage and import the Markdown fixture and a small HTML
  file with a script tag into a temp XDG data root; print coverage/diagnostics and prove
  the script was dropped and no socket was opened.

## Phase Performance and Security Boundaries

- Staging is O(source bytes) with a single hash pass; blobs are capped by
  `MAX_SOURCE_BYTES`, and reads re-verify the hash before returning bytes.
- HTML parsing uses the stdlib `html.parser` with a bounded output buffer; it performs no
  network, filesystem, entity-expansion or code-execution operation, and active content
  is dropped with diagnostics.
- No dependency is added; PDF/DOCX is refused unless the separate gate passes.

## Phase Risks and Mitigations

- Risk: HTML conversion silently loses content.
  Mitigation: element coverage, unmapped spans, dropped-active diagnostics and tests on
  tables/code/links.
- Risk: source staging duplicates blobs or trust the declared media type.
  Mitigation: content-addressed keys, metadata verification, magic/UTF-8 checks and
  idempotency tests.
- Risk: a PDF/DOCX dependency is added informally.
  Mitigation: qualification gate, dependency ledger update requirement and a refusal
  adapter that is the default.
- Risk: importers fetch remote resources or read arbitrary paths.
  Mitigation: inert string destinations, socket spy tests, no URL/path I/O.

## Phase Completion Checklist

- Source staging is immutable, idempotent and XDG-only.
- Markdown/HTML/text imports produce IR with coverage and explicit diagnostics.
- PDF/DOCX has an evidence-backed ADOPT/DEFER decision; default refusal is tested.
- No new dependency is admitted without the dependency gate.
- `index.md` task checkboxes are updated immediately after verified completion.
