# Phase 2: Portable records and vault validation

Plan: [index.md](index.md)
Tasks: 3–4
Depends on: Phase 1 / Tasks 1–2

## Objective

Decode and validate a portable knowledge snapshot from the authoritative vault without writing it, changing frontmatter, or trusting text that claims to be approved.

In scope: read-side codecs, migration preview and validation. Out of scope: vault writes, Git conflict resolution and changes to v1-02 parsers.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `tests/fixtures/vault/.knowledge/` | legacy policy, decisions, relations, sources and hashed original | Real compatibility inputs; retain untouched |
| `src/knot_base/domain/frontmatter.py` | `parse_frontmatter` | Existing bounded YAML subset |
| `src/knot_base/domain/vault.py` | `VaultInventory`, `inventory_digest` | Existing canonical metadata/asset inventory and revision inputs |
| `src/knot_base/adapters/note_reader.py` | `VaultNoteReader.read` | Guarded access to manifest, note, and archive bytes |
| `src/knot_base/runtime/safe_read.py` | `open_root`, `read_regular`, `hash_regular` | Keep an open root descriptor and reuse guarded relative reads |
| `src/knot_base/adapters/vault_scan.py` | `FileSystemVaultInventoryProvider.scan`, `_entry_for` | Today opens its own root and applies per-file hash limits |
| `src/knot_base/application/links_report.py` | `build_links_report` | Existing navigation and asset diagnostics |
| `src/knot_base/domain/diagnostics.py` | `Diagnostic`, `DiagnosticBag` | Bounded stable lint output |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/knowledge_codec.py` | create | Closed schema and deterministic, non-writing codecs |
| `src/knot_base/domain/diagnostics.py` | modify | Add knowledge lint codes to existing taxonomy |
| `src/knot_base/application/knowledge_snapshot.py` | create | Load, validate and classify knowledge records from inventory |
| `src/knot_base/adapters/vault_scan.py` | modify | Extract descriptor-based scan/budget seam; retain existing public behavior |
| `src/knot_base/adapters/knowledge_reader.py` | create | Own the pinned read session and independent observations |
| `src/knot_base/domain/links.py` | modify | Extract a public single-wikilink resolution entry point using the existing resolver |
| `tests/unit/test_knowledge_codec.py` | create | Strict JSON/legacy compatibility and round trips |
| `tests/integration/test_knowledge_snapshot.py` | create | Actual predecessor fixtures, conflict and byte-safe integration |

## Task 3: Specify strict portable record codecs

### Intent
Keep Obsidian readable and make typed records independently mergeable in Git.

### Implementation Steps
1. Define `decode_record(path, raw)` and `encode_record(record)` in `domain/knowledge_codec.py`. Schema v2 envelope has exactly `schema_version: 2`, `record_type`, and `record` (typed fields named as in Phase 1). Every nullable field is explicit JSON `null`; field and enum spelling is exact; lists preserve semantic order only for trails and transformation sequences, otherwise sort ID lists and reject duplicates. Encode with UTF-8, sorted keys, no NaN, two-space indent and LF; hash the canonical compact sorted-key UTF-8 JSON form internally. Reject duplicate keys at every nesting level, non-finite values, invalid UTF-8/surrogates, wrong scalar types, unknown fields/versions, duplicate record IDs and mismatched filename IDs. Catch bounded decode/validation errors before constructing graph values.
2. Use `.knowledge/{sources,evidence,claims,relations,decisions,transformations,events}/<id>.json`, and `.knowledge/policy.json` for one policy. `Source.record` has `id`, `content_hash`, `media_type`, `size`, `origin`, `archive_path`, `attribution`, `observed_at` (flattened `SourceRef`). Tagged origins/anchors and endpoint objects use `kind`; endpoints contain `id`; the two spans serialize existing named fields. UUID basenames must match their IDs. New source IDs must match v1-02 `domain/sources.py:source_id_for`; accept `src-0001` and other existing `src-` names only in legacy views (ASCII alphanumeric/hyphen, max 128 characters, no case folding). `Note`, `EntityAlias` and `KnowledgeTrail` are version-2 Markdown projections, with no separate JSON files.
3. Compile v1 to read-only legacy views by directory and known shape, never by self-asserted status. Keep entire valid raw v1 JSON (including unknown extension values) and report `legacy_record_needs_review`. Legacy source digest/locator/archival references are inspectable and checked, but labels and path-based mappings do not acquire exact evidence. Legacy relations/decisions cannot confer verification or publication; preserve original IDs, evidence text and mappings in the view. Unknown v1 shapes/version and malformed/conflicted records are quarantined. A conversion preview lists raw digest, proposed fields that can be mapped, missing IDs/evidence/decision references and retained origin; it emits no rewritten files. Migration application belongs to the production writer.
4. Define deterministic interchange envelope `{schema_version:1, records:[{path,raw_text}], snapshots:[{path,sha256}], note_paths:[path]}`. Order all lists by relative path and require `note_paths` to equal the note subset of `snapshots`. Include all valid v2 and recognized v1 records, including valid rejected history and inspectable inert candidates; quarantined raw bytes remain in the vault and cause normal export to fail rather than silently drop them. Include every eligible note and the present companion files used by knowledge validation, including recognized legacy archive bytes; `records` preserves exact original UTF-8 record text, including line endings. Reject duplicate, disallowed and overlapping manifest paths. Reimport decodes the wire records as the sole metadata input to the same validator, checking the companion path/digest manifest against guarded vault bytes. Destination metadata is neither required nor used for reimport. Export is not a self-contained vault backup; reimport never writes files.

### Required Interfaces and Contracts
- `decode_record` yields typed record, legacy view, or lint finding; `encode_record` emits v2 only. `subject_digest(record_type, record)` hashes the canonical envelope with `publication` omitted; decision matches both this digest and subject/type, and its outcome matches the publication state. `evidence_digests` must exactly match the canonical evidence-envelope digests of the subject's evidence IDs, with no missing or extra IDs. Referenced anchor, asset hash or evidence changes cannot retain a prior verification by reusing the same ID.
- `claim_binding_digest` is SHA-256 over compact canonical JSON `{subject_digest, evidence_digests}` from the already independently validated accepted claim. A relation decision must match exactly one digest entry per distinct claim endpoint; note endpoints contribute no entry. The verifier recalculates each from the current accepted claim and its evidence envelopes. A reapproval of identical content under a different descriptive decision ID keeps bindings stable; materially changed claim content or evidence requires a new relation decision.
- Bounds: max 256 KiB per JSON record, nesting 24 (preflight with an iterative string/escape-aware depth check), max 25,000 records and 64 MiB total decoded file bytes per graph snapshot, max 64 MiB encoded interchange, max 512 elements in each typed record list, max 8 KiB per prose field. Apply decoder prechecks to interchange before accepting input. Reject Unicode controls in IDs, filenames and attribution labels; keep prose inert, allowing newline/tab. Exact error classifications: `invalid_knowledge_record`, `unsupported_knowledge_schema`, `knowledge_limit`, `knowledge_conflict`, `unsupported_relation_type`, `invalid_knowledge_timestamp`, `legacy_record_needs_review`.

### Requirement Evidence
Original Request — Required scope 1, 5, 6 and Acceptance criteria. `docs/vault-format.md` — portable metadata directories and fixture marker semantics. Index reconciliation covers legacy versus v2, missing companion snapshots, and independent/conflicting Git changes.

### Error Handling and Logging
Recognize Git markers beginning a line (`<<<<<<< `, `||||||| `, `=======`, `>>>>>>> `) only outside JSON strings; on JSON decode failure give `knowledge_conflict` for such inputs. No partial record parse or lossy export. DEBUG `knowledge_records_decoded` counts by schema/result and WARN `knowledge_record_refused` with a code; never log raw Git markers, record values or digests.

### Tests
`tests/unit/test_knowledge_codec.py`: v2 round-trip for every record type, exact v1 fixture preservation, hostile duplicate keys and nesting, boolean-as-number, invalid timestamps, nonfinite numbers, conflict markers versus quoted prose, byte caps and migration-preview refusal to promote.

### Acceptance Criteria
Two devices reading the same records get identical typed values; decoding v1 or conflicted records never upgrades or rewrites them.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_knowledge_codec.py` — strict codec, temporal and losslessness cases pass.

## Task 4: Validate linked knowledge snapshots

### Intent
Assemble a coherent read model, lint repairs and retain lineage without pretending that Git authorship or a JSON label is an approval authority.

### Implementation Steps
1. Implement `load_knowledge_snapshot(inventory, reader, parser, record_input)` using `GuardedNoteReader`, `StructuredDocumentParser`, `classify_identities`, and the existing inventory/tree/link seams. `record_input` is tagged `vault` or `interchange`: decode JSON only at declared paths; in interchange mode project the in-memory records and disregard destination metadata entries in observation, decoding and export parity. Keep general vault/link inventory and actual companion bytes. Ignore documentation and treat originals as opaque bytes.
2. Implement `KnowledgeReadSession` in `adapters/knowledge_reader.py`. Identify the absolute root, open it once with `open_root`, compare the descriptor device/inode with `identify_vault`, and keep it for both scans, payload reads and any excerpt. Split the existing scanner's walked-entry loop into a descriptor-based method with optional path-based hash selection and budget reservation callback; ordinary `scan` delegates with current defaults. Knowledge inventory walks all eligible paths for identity/navigation, hashes notes and selected records for the first observation, and verifies each payload read against that hash; guarded-read/hash referenced companions on that descriptor and include them in both observations. Check a second independently hashed manifest of the same relevant inputs, including additions/removals and unavailable status, and revalidate root path device/inode before publishing output. Do not compare `inventory_digest` alone: it omits missing hashes, link count and root identity. Compare sorted `(path, kind, size, link_count, digest-or-unavailable-code)` entries for inputs used; bind graph revision to that verified logical manifest and the exact raw record hashes (including wire input). Device/inode is a local guard, not part of interchange identity. This detects observed drift and descriptor swaps; it does not promise a filesystem-atomic snapshot. A stable malformed record is quarantined; drift yields `STALE_REVISION`, and an I/O failure or unsafe required input uses the existing typed error after catching root-open failures. No older graph is served as current.
3. Reserve budget before IO/parse: per command total 512 MiB guarded read/hash, charging file size for every pass and payload fetch; at most 10,000 notes and 500,000 retained IR items (blocks, headings, anchors, inline refs counted together) in addition to Phase 2 record caps. Use existing inventory walk/depth/diagnostic limits. Group each evidence read by path/hash; do not hash unrelated archive/attachment content. Refuse a cap breach with `knowledge_limit`/`INVALID_ARGUMENT` and no graph output. Optional missing companions get explicit findings and are included as unavailable in both observations; an unexamined note or changed presence/hash blocks complete results.
4. Read `id`, `kb_schema`, `type`, `title`, `aliases` from existing frontmatter entries. Valid v2 note requires `kb_schema: 2`, a recognized `type`, and a scalar title; absent `kb_schema` is legacy, valid existing `type` or `reference` and filename stem as fallbacks. Unsupported/duplicate reserved keys are linted; quarantine every note sharing a UUID and any dependent record that cannot bind its endpoint. No generated IDs or changes to note bytes. Parse trail steps only from v1-02 list IR: each top-level numbered item on one line in a trail note is `N. [[target]] — explanation [evidence:<uuid>]` with one or more evidence markers at end; `N` is contiguous from 1. Reject unresolved/ambiguous targets, malformed markers or evidence, without touching surrounding prose.
5. Validate in passes: ID maps → references and original evidence → claim decisions/bindings → relation decisions → lineage/supersession. Claim endpoints participate in confirmed traversal only if accepted with matching decision and exact evidence. Require each accepted `explicit`/`verified` relation to match the current binding of every claim endpoint as well as the relation's own subject/evidence; require at least one citation and every citation valid for its declared binding. Retain stale historical assertions for audit and exclude them from current traversal if the citation was current-bound. A rejected relation belongs to history only. An accepted `inferred`, `verified` without evidence/decision, suggestion labeled accepted, or decision mismatch is flagged `invalid_verification` and never promoted. Treat decision records as descriptive, not cryptographic identity proof, and never mint permits.
6. Lint `duplicate_note_id`, `missing_link_target`, `missing_attachment`, `orphan_evidence`, `stale_source_anchor`, `invalid_evidence`, `invalid_verification`, `knowledge_conflict`, `unsupported_relation_type`, `invalid_knowledge_timestamp`, `contradictory_claims`. Use `DiagnosticBag` and its capped sort; record counts of omitted diagnostics. Contradictions are explicit `contradicts` edges between claims with overlapping validity and compatible software/version scope; never infer semantic contradiction from text. A `supersedes` edge must bind both claims, have `observed_at`, and be acyclic; detect cycles iteratively, quarantine participating supersession edges, and retain old claims and events. Record-only decisions/maps/events lacking references are linted, with no auto-repair.
7. Resolve `source:<exact-id>` as a distinct reference in the knowledge report using the portable source map; report missing source/original and never fetch. Lift the single-reference dispatch from `resolve_links` in `domain/links.py` for reuse by the knowledge resolver; take an explicit origin path from a valid UUID and use the existing v1-02 wikilink scanner to produce the reference. Keep bulk reporting and `vault inspect` behavior compatible. For exact anchor joins require a unique v1-02 locator and valid owner UUID beyond resolver `resolved` status. Do not use coarse HTML converted-output offsets as exact evidence: validate raw spans against `SourceRef` or surface unavailable/approximate mapping. XDG staging remains separate.

### Required Interfaces and Contracts
- `KnowledgeSnapshot` holds revision/content digest, note/record maps, classifications (`confirmed|candidate|history|quarantined`), diagnostics and completeness flag. Stable diagnostic ordering by existing `Diagnostic.sort_key`; record/reference order sorted by kind and stable ID. `orphan_evidence` means valid evidence unused by any valid claim, relation, trail, map or event. A missing target diagnostic is separate.
- `Decision` identity, actor and matching digest do not authorize writing or prove external actor authenticity. Stale or missing evidence remains inspectable by status; logs do not expose companion paths, source URI, actor, statements or quotes. Keep bounded dictionaries of IDs and validated evidence metadata; release each raw note after extracting required facts unless referenced during the current bounded evidence batch.

### Requirement Evidence
Original Request — HHKR scopes 1–2, 4, 6, Required scope 6–7, 9 and clone/export acceptance. `docs/v1-02-v1-03-handoff.md` — consumer boundaries. Index reconciliation covers duplicate identity, read drift, conflict, approvals and evidence state combinations.

### Error Handling and Logging
Return bounded diagnostics with an explicit partial quarantine state. Any input budget breach or drift is an error for graph construction, not a successful empty graph. DEBUG `knowledge_snapshot_validated` with counts; WARN `knowledge_snapshot_partial` scoped to counts and diagnostic codes; hard failures use existing CLI `Result`/exit mapping.

### Tests
`tests/integration/test_knowledge_snapshot.py`: actual `tests/fixtures/vault` (legacy records and retained original), `tests/fixtures/rich-vault` (duplicate IDs, missing links, CRLF), same-size note and companion edits between scans, root replacement during read and before output, cap breaches, symlink/hard link/cross-device refusal, claim/evidence edits under stable IDs, false verification, supersession cycles, conflicting cases and lint cap. TDD for untrusted approval and guarded reads.

### Acceptance Criteria
Stable snapshot validation recovers valid records without canon edits; colliding identities, evidence failures and invalid approval claims are never accepted into confirmed adjacency.

### Verification
`.venv/bin/python -m pytest -q tests/integration/test_knowledge_snapshot.py tests/unit/test_safe_read.py` — legacy inputs and unsafe cases pass.

## Phase Risks and Mitigations
- Hand-authored records and merge conflicts: closed schemas, exact references, no last-writer-wins and no authority from decoded data.
- No YAML/JSON libraries admitted; use existing frontmatter scanner, stdlib JSON, existing read budgets and count caps.

## Phase Completion Checklist
- Execute both task commands and compare predecessor fixture manifests before/after.
- Offline checkpoint: decode the existing specimen relation as legacy and explain its exact repair gaps without upgrading it.
- Update Tasks 3–4 in `index.md` only after verification.
