<!-- aif:plan-mode:ultra -->
# Ultra Implementation Plan: v1-02-vault-source-ingestion

Mode: ultra
Branch: none (implementation on the existing `main`; `git.create_branches: false`)
Created: 2026-12-07

## Original Request

/aif-plan ultra v1-02-vault-source-ingestion

# Knot Base v1 / v1-02-vault-source-ingestion

Planning task: **Rich Obsidian vault parsing and heterogeneous source ingestion**.
Use the exact plan ID `v1-02-vault-source-ingestion`.

## Non-negotiable project context (apply to every phase)

Product: **Knot Base** (`knot-base`, command-line executable `kb`). A local-first, human-guided **knowledge compiler**, not merely a chatbot or RAG demo. It transforms heterogeneous sources and existing rich Obsidian articles into a coherent, readable, interconnected personal encyclopedia. The user wants to freely restructure old articles, while preserving evidence and the original source. The initial vault may be small; design for incremental growth, not premature distributed infrastructure.

Architecture principles and constraints:
- **Linux-first**: Python 3.12+ on current Linux distributions (including Arch-derived Linux); use XDG config/cache/data directories, pathlib, UTF-8, no platform-specific GUI requirements. Provide reproducible CLI tests runnable on Linux without a network.
- **100% open-source libraries**: only dependencies and runtime components with verified OSI-approved licenses (including transitive dependencies). No closed-source libraries, SDKs, plugins, hosted databases, mandatory SaaS or proprietary binaries. Verify license and maintenance before adopting a tool, document SPDX/license provenance and compatibility. An optional external LLM HTTP API is allowed only through a freely licensed HTTP client and must not be required for local/offline operation or tests. No proprietary SDK.
- **Git-first / main-only**: Git is enabled, but never create branches, worktrees, pull requests, or automatically push. All implementation happens on the existing `main` branch. Do not disable Git to avoid branches. Planning must not implement the feature. Honor `git.create_branches: false` and `workflow.plan_id_format: slug`.
- **Obsidian-native knowledge format**: human-readable Markdown with YAML properties, `[[wikilinks]]`, embeds, tables, diagrams, code blocks, formulas, callouts, attachments and citations. Knowledge must remain useful if Knot Base is uninstalled. No proprietary storage format as sole source of truth.
- **UUIDv4 for every canonical note** in YAML property `id`, independent of filename/path. Existing non-UUID IDs and duplicates require a reviewed migration, never silent replacement. UUIDs remain stable across rename, restructuring and devices; child/new notes get new UUIDv4. External source IDs and chunk IDs are separate namespaces.
- **Provenance and information preservation**: retain or archive original materials/attachments with source references, hashes and source-to-output mappings; keep rich tables, images, code, formulas, citation contexts and meaningful detail during refactoring. Never silently summarize away data or claim all meaning can be machine-verified.
- **Human approval required for every persistent knowledge write**, including UUID migration, moving/archiving notes, adding links, revising tables or generated diagrams. Analysis and indexing may be automatic; durable write operations are staged as explicit, reviewable ChangeSets. LLMs must not have unrestricted filesystem-write tools. All changes checked against hashes/UUIDs immediately before apply; recover from partial failures; no data loss.
- **One canonical Git-synced Markdown vault**, plus **local rebuildable runtime** (SQLite FTS5, graph/vector indices, caches, logs, models, working queues) under XDG paths. A second *optional* private Git repository may later synchronize immutable content-addressed expensive results; never Git-sync a live SQLite database, process lock, mutable queue, secret, or running job. Vault is always authoritative if state lags.
- **Modular providers** for document parsing, LLM, retrieval, embeddings, graph extraction, cache, and approval. Favor small, explainable components over heavyweight frameworks. Build a vectorless lexical+graph baseline, permit optional local embeddings; PageIndex, QMD, OpenKB, Cognee, Graphify, LightRAG, Graphiti, HippoRAG, Docling, MarkItDown etc. are comparison/reference candidates, not mandatory dependencies. Evaluate any candidate's real license, resource cost and interface before adoption.
- **v1 = functional, safe CLI** and reproducible tests; **v2 = all end-user controls inside Obsidian/plugins**, with no separately developed visual editor. Preserve API boundaries for future ACP/MCP/Obsidian integration, but do not build a v2 GUI during v1.
- Maintain user sovereignty: opt-in network calls, redact secrets and sensitive source content from logs, never execute code inside imported documents, prevent path traversal/symlink escape, prevent prompt-injection from source content influencing tools/permissions.

Planning instructions:
- Use **ULTRA mode only**. Generate a genuine AI Factory ultra bundle at `.ai-factory/plans/<EXACT_PLAN_ID>/index.md` plus `phase-NN-*.md` and the required `&lt;!-- aif:plan-mode:ultra --&gt;` marker, using the installed skill's format. Do not flatten to a single conventional plan.
- Exact ID has already been specified in the first line. Make the canonical description slug and output directory **exactly that ID**; no `feature-` prefix, no autogenerated sequential prefix, no alternative name. If generation produces a different name, correct it before completing.
- This command is planning only. Inspect actual repository structure, existing `.ai-factory` context, code and tests; give file-level implementation steps and concrete contracts without pretending code exists. Do not implement tasks or create branches.
- Default preferences unless repo/project rules explicitly require stricter settings: tests=yes (failure, property-based and integration tests where relevant); logging=verbose development logs but redacted; docs=yes; incremental commits on `main` during eventual implementation; methodology=TDD for security-critical code, otherwise explicit tests and deterministic behavior; ask no redundant questions when these defaults answer them.
- Clearly enumerate dependencies on earlier numbered v1 plans and verification gates; do not duplicate or silently reimplement their work. If previous plan is missing/incomplete, label a preflight blocker and limit this plan to design, rather than claiming implementation readiness.
- Every phase must specify affected modules/files, data contracts, ordering, edge cases, error handling, acceptance tests, Linux commands, licensing checks, performance and security boundaries. List **in scope**, **out of scope**, risks, definition of done, and a small offline demonstration.


> **Preflight for this numbered plan:** `v1-01-project-foundation-architecture` has already been implemented and must first be reconciled using `v1-01-existing-plan-and-implementation-retrofit.md`. Before planning, inspect the real code and verified v1-01 contracts. Do not assume HHKR APIs or tests exist simply because they appear in an earlier planning prompt. If the retrofit is missing, state a specific blocker and produce a conditional implementation plan rather than claiming the foundation is ready.

## Dependencies
Requires the contracts, Linux packaging, fixtures and security guidelines from v1-01. Do not bypass the future approval gate when adding UUIDs or importing canonical content.


## Goal
Read an existing small/medium Obsidian vault **without destructive rewriting**, analyze already-written rich articles, and produce loss-aware, structure-preserving intermediate representations. Provide import/read-only dry-run and staged source onboarding that enables semantic refactoring in plan 05.


## Mandatory HHKR architecture context (December 2026 refinement)

Knot Base now uses **Hierarchical Hybrid Knowledge Retrieval (HHKR)** as an *architecture and measurable retrieval hypothesis*, not as a product dependency. The aim is to reuse a document's meaningful structure rather than relying only on arbitrary fixed-size chunks:

- **Canonical truth**: approved UUIDv4 Markdown notes, source evidence and typed, human-confirmed relationships in the Git-synced vault. Index structures (`StructuralNode`, vectors, FTS rows, cached summaries, relationship candidates) are **derived and rebuildable**; never silently turn every heading into a note.
- **DocumentTree** represents document -> section -> subsection -> block/fragment; **KnowledgeGraph** represents links and typed semantic relations *across* notes/claims. The two have separate IDs and APIs. Internal node IDs reference the owning canonical note UUID and source spans and need not survive arbitrary document rewrites. File renames must not mutate note UUIDs.
- **Four indexes**: structural hierarchy, lexical (FTS5/BM25), semantic (optional locally computed embeddings), and cross-note graph. A short note may be one node; long Markdown uses headings; tables/images/formulas/fenced code stay intact as structural elements. PDF parsing and hierarchical indexing are separate concerns; PageIndex is never mandatory.
- **Retrieve globally, expand locally**: get lexical/semantic/graph candidates; fuse/rerank when justified; selectively add parent/child/sibling context and linked evidence; deduplicate overlapping spans; enforce strict model-aware context budgets. Original sources outrank generated summaries when citing evidence.
- **Adaptive L0-L3**: L0 deterministic direct search with no generative LLM; L1 structural expansion and context assembly; L2 optional reasoning over trees; L3 optional iterative cross-document/graph search. Never trigger expensive levels unconditionally, and refuse unsupported queries explicitly instead of fabricating grounded answers.
- **Token discipline**: incremental, content-hash/version-aware indexing, optional heading-aware local embeddings, lazy summaries, bounded graph depth, optional local reranking, disabled-by-default external APIs, and comparative tests before adding GraphRAG/PageIndex/RAPTOR/Qdrant/LangGraph or similar infrastructure.

**Ownership**: v1-01 supplies interfaces/contracts only; v1-02 implements structure extraction; v1-03 implements typed cross-note graph/provenance; v1-04 implements retrieval; v1-05 uses it for knowledge compilation; v1-06 safely applies reviewed changes; v1-07 benchmarks alternatives; v1-08 hardens the Linux/multi-device experience. When in doubt, preserve the prior plan's responsibility boundaries.


## HHKR-specific scope to implement in THIS plan

1. Consume the actual `DocumentTree`, `StructuralNode`, `SourceSpan` and UUID contracts from the **retrofitted and verified v1-01 implementation**. If an expected contract is absent, report a specific preflight failure; do not introduce a competing second model.
2. Implement **source-aware structural parsing** for existing Obsidian Markdown: document/root, ordered heading sections, paragraphs, lists, code fences, Mermaid blocks, MathJax, tables, images/embeds, frontmatter, callouts, nested headings and citations. Preserve exact source span/original bytes or a demonstrably loss-aware representation. Never run a generative LLM to infer headings that are already present.
3. Implement deterministic heading-level hierarchy, block boundaries and ordering; short notes may be a single node. For oversized sections, segment at logical paragraph/list boundaries without splitting tables, formulas, code, images or nested embeds; include original heading path as context metadata.
4. Specify and implement a **stable-as-possible derived node identity** policy (heading path + occurrence/anchor + source fingerprint or a documented matcher) and incremental diffing. UUIDv4 remains exclusive to canonical notes and does not change on rename; derivative node identity may change after arbitrary restructuring and must be invalidated safely.
5. Output a **versioned structural manifest** per note/source, retaining parent-child relationships, links to original content spans, image attachment hashes, and diagnostics for malformed Markdown, invalid anchors, duplicate headings, unicode offsets, CRLF/LF, symlink/case collisions and unresolvable transclusions.
6. Treat external PDF/DOCX/HTML adapters as **document parsing** rather than PageIndex-based index storage. Permit optional Docling/MarkItDown only when open-source licensing and output fidelity have been tested; PageIndex may be an optional later tree/reasoning adapter, not a mandatory PDF parser. No SaaS parser or proprietary runtime.
7. Test structural reconstruction and **non-loss of original data**, including literal numeric table values, escaped Markdown pipes, equations, code, local images and diagrams. Generate a source-block coverage report and deterministic snapshots suitable for the later compiler and ChangeSet.
8. Produce the structural tree as **read-only derived data**; UUID migrations and any proposed source normalization remain proposal drafts until v1-06. No direct mutations of the actual Git Vault or its attachments.


## Additional acceptance checks

- Linux offline tests parse a Russian+English nested rich article; every structural node has owning note UUID + source span; parent/sibling lookup works; full original bytes/asset references are recoverable.
- An unchanged article or mere path rename does not spuriously generate a changed canonical UUID; changed sections invalidate only appropriate derived nodes/cache entries where feasible, with a documented fallback.
- No PageIndex, LLM, embeddings, Qdrant, LangGraph or external service is necessary for baseline parsing.


## Required scope
1. Create a full vault inventory with safe path canonicalization, symlink handling, `.obsidian` exclusions, ignored/generated folder rules, Markdown detection, attachment ownership, duplicate filenames, broken `[[wikilinks]]`, embed targets, case-sensitive Linux paths and UTF-8 quirks. Never modify a file while inventorying.
2. Parse Obsidian-flavored Markdown into a typed document AST or rich intermediate representation preserving **exact source spans** and round-trip fidelity for YAML/frontmatter, ATX/setext headings, block IDs, heading anchors, lists, nested embeds, callouts, fenced code, Mermaid, MathJax, HTML comments, tables with alignment/escapes, images/media captions, citations, links, footnotes and whitespace.
3. Resolve and validate Obsidian relative and shortest-path wikilinks and embedded sections, without assuming that basename is unique; distinguish source links from links into the canonical wiki.
4. Implement a **dry-run** legacy ID inventory/migrator: valid UUIDv4, missing, duplicate, existing non-UUID ID, metadata parse failures; propose (not directly apply) UUIDv4 frontmatter edits for review through plan 06. Maintain a migration alias/remapping strategy; do not silently overwrite existing IDs. UUIDv4 only for canonical notes, separate IDs for raw sources and chunks.
5. Support original rich Markdown as a first-class source, including in-vault tables/images that will be preserved and re-used during compilation. Define immutable source snapshots and source-to-element mappings; content hashes must reflect relevant metadata/assets.
6. Design secure external source adapters with a limited working implementation: Markdown, HTML and text import; opt-in PDF/DOCX via properly licensed Docling or MarkItDown adapter after license and parser-quality assessment. Unsupported formats return explicit errors rather than corrupted Markdown. All imported assets have hashes and MIME/path checks.
7. Implement idempotent incremental discovery and change detection based on source hash and referenced-asset hashes; precise local cache invalidation, deterministic processing order, interruption/resume checkpoints, no duplicate imports.
8. Surface parse diagnostics / 'unmapped content' report with exact source locations. Preserve tables/formulas/code/media byte-for-byte unless an explicitly proposed transformation is approved later.
9. Make import and UUID migration safe under dirty Git worktrees and files changed concurrently; detect stale reads before preparing proposals. Never use Git reset/clean on user files.
10. Create fixtures for a long Russian article with Markdown tables, an image, Mermaid, formulas, code, nested embeddings and mixed Russian/English links; tests for round-trip and content coverage.


## Out of scope
No automatic article rewriting, no bulk LLM semantic classification, no direct canonical wiki updates, no proprietary OCR SDK, no automatically calling remote converters.


## Acceptance criteria
- Inventory 100% read-only; repeated scans on an unchanged vault yield the same manifest and no file changes.
- Parser detects/preserves all rich elements; round-trip or span-preserving reconstruction is covered by golden tests, including content of tables, image links, code and formulas.
- Missing/duplicate/invalid UUIDs are reported with proposed changes but remain untouched before plan 06 approval; valid UUIDv4 remains unchanged across renames.
- External parser adapter does not silently discard content; explicit coverage diagnostics and failing import tests are included.
- Linux security tests cover symlink/path traversal, malicious HTML/file paths, malformed YAML, unsupported binaries, and Git-concurrent modifications.

## Settings

- Testing: yes (unit, property-based, integration, architecture, golden-snapshot and offline CLI tests).
- Logging: verbose development logs, structured and redacted on stderr; never source bytes, absolute user paths, link targets or prompts.
- Docs: yes (mandatory documentation checkpoint at completion).
- Methodology: TDD for path safety, YAML/frontmatter bounds, link rejection, identity drafts and Git concurrency; deterministic fixture tests elsewhere.
- Git: enabled; implementation on the existing `main`; no branches, worktrees, PRs or automatic push. `git.skip_push_after_commit: true`.
- Plan ID and canonical slug: `v1-02-vault-source-ingestion`; `workflow.plan_id_format: slug`; no numeric prefix.

## Roadmap Linkage

Milestone: "v1-02 — Vault source ingestion and identity"
Rationale: The plan delivers the roadmap item's read-only vault inventory, lossless Obsidian parsing, UUID diagnostics and reviewed migration drafts without applying canonical writes.

## Requirements Reconciliation

Authority: the Original Request governs this plan's product behavior; `.ai-factory/ROADMAP.md` and the v1-01 index's "Numbered v1 Dependency Graph" govern milestone numbering and predecessor ownership; v1-01 code and ADR 0006 govern contract shape. The v1-01 index's "Retrofit Amendment (2026-12-07)" and the Original Request use older labels for compiler/apply. The numbered graph and roadmap agree on v1-04 compiler and v1-05 review/apply; this plan neither assigns downstream HHKR execution to a slot nor changes downstream scope. The named retrofit record is absent: v1-02 implementation is blocked until Task 1 produces the record and demonstrates that the consumed contracts and local gates pass.

| Decision / supported combination | Source path and section | Verification evidence |
|---|---|---|
| Inventory, parsing and draft generation never mutate vault bytes, attachments or Git index; repeated scans return identical manifests | Original Request — Required scope 1, 9; Acceptance criteria 1 | Task 4/24 integration tests hash the fixture before/after; Task 20 read-only Git probe tests |
| Notes with globally unique valid IDs can produce structural nodes (`NoteId`, `StructuralNodeId`, exact `SourceSpan`); missing, duplicate and unexamined IDs can still have a lossless IR but cannot produce a canonical note tree | HHKR scope 1–3, 7; Original Request Required scope 4; v1-01 `src/knot_base/domain/structure.py`, ADR 0006 | Tasks 10–12/15 plus Task 24: duplicate or unexamined sibling with `--require-tree`, empty note and malformed frontmatter |
| `DocumentTree` remains the single structural model; no competing AST is written to Markdown; note UUIDs never change on rename | v1-01 `structure.py`, `identity.py`, ADR 0006; HHKR scope 1/4 | Tasks 2/10/11 tests; Task 24 rename scenario |
| Rich blocks stay byte-preserved: tables (alignment, escaped pipes, numeric cells), formulas, code, Mermaid, images, callouts, citations, block IDs, CRLF/LF | Original Request — Required scope 2, 8, 10; Acceptance criteria 2 | Tasks 8/9/24 golden snapshots on the bilingual fixture |
| Missing, duplicate and invalid scalar IDs can produce inert drafts on a verified base; malformed metadata and unexamined notes produce findings without edits | Original Request — Required scope 4; v1-01 dependency graph slot 02 | Tasks 15/20/24 tests; drafts live under XDG and are marked `no_apply` |
| PDF/DOCX support is conditional on a passed OSI-license and fidelity gate; otherwise the CLI returns an explicit refusal, never corrupted Markdown | Original Request — Required scope 6; project dependency policy; Acceptance criteria 4 | Task 18 gate record and refusal tests; Task 24 unsupported-binary test |
| Structural scans reuse content-keyed parse metadata and re-resolve links against the current inventory; fingerprint changes invalidate artifacts, including when a new path makes a link ambiguous without changing the owner's bytes | Original Request — Required scope 3, 5, 7; Acceptance criteria 1 | Tasks 13–14/19–21; Task 24 compares cold/warm/rebuilt manifests and covers moves, previously missing targets, new ambiguity, and interrupted or stale runs |
| Dry-run and persisted import use the same validation and input-to-output mappings; only persistence differs | Original Request — Required scope 5–8 | Tasks 16–18/22/24: multibyte HTML, CRLF Markdown, size boundaries, explicit/auto media, and no writes on dry-run or refusal |
| Diagnostics carry stable codes and exact locations when a source range exists; filesystem, Git and EOF findings may have only a path or insertion offset. Logs remain allowlisted and redacted | Original Request — Required scope 8; `docs/threat-model.md` T1/T9 | Tasks 2/9/22 tests; Task 23 threat-model mapping |
| Linux, offline, stdlib-only baseline; no SQLite/FTS5, network client, LLM, embeddings or new dependency is required | Project context; ROADMAP v1-06 blocker; v1-01 evidence | Tasks 1/24 dependency and network-namespace checks; Task 23 dependency note |
| **Conflict resolved:** Original Request says "approved later by plan 06" and "compiler in plan 05"; current ROADMAP makes v1-04 the compiler and v1-05 review/apply, and v1-01's graph agrees. This plan therefore creates drafts only and assigns apply to v1-05; the "plan 06" wording is recorded as stale rather than followed | ROADMAP milestones v1-04/v1-05; v1-01 index "Numbered v1 Dependency Graph"; Original Request — Required scope 4 and HHKR ownership | Task 15 keeps `no_apply: true`; Task 24 asserts no `ChangeSet`/`ChangeApplier` path exists in v1-02 |
| **Conflict resolved:** Original Request assigns external source adapters to v1-02 while ROADMAP gives v1-03 "Sources and parsing". The Original Request governs this plan's scope, so a minimal inert Markdown/HTML/text staging adapter is implemented here; the broader source pipeline, graph extraction and provenance mappings remain v1-03 | Original Request — Required scope 5/6; ROADMAP v1-03; v1-01 graph slot 03 | Tasks 16–18 scope fences and `UNAVAILABLE` refusal tests; Task 25 handoff names the v1-03 boundary |

## Preflight Status and Conditional Gate

The requested reconciliation file `v1-01-existing-plan-and-implementation-retrofit.md` does not exist in the repository. However, v1-01 `index.md` contains a "Retrofit Amendment (2026-12-07)", Phase 5 Tasks 13–18 are marked implemented, and the real code/tests match the claimed HHKR contracts. Local evidence re-run during planning:

- `.venv/bin/python --version` → `Python 3.12.14`.
- `TMPDIR=/tmp/opencode .venv/bin/python -m pytest -q --basetemp=/tmp/opencode/kb-verify` → `185 passed, 2 skipped` (the two skips are installed-wheel and no-SQLite CI assertions).
- `.venv/bin/python -m ruff check src tests tools` → `All checks passed!`.
- `.venv/bin/python -m mypy` → `Success: no issues found in 22 source files`.
- `.venv/bin/kb version` → `0.1.0`; `.venv/bin/kb doctor --json` → `ok: true` with `fts5: NOT_ADOPTED`.
- `git symbolic-ref --short HEAD` → `main`; working tree clean at planning time.

Conditional gate: Task 1 must write `docs/v1-01-existing-plan-and-implementation-retrofit.md` with the verified per-contract PASS/PARTIAL/NOT RUN table and re-run the gates before any other task. The qualified dependency/installed-wheel and network-isolated CI gates remain **NOT RUN** because no operator wheelhouse is available; they block release evidence, not local implementation. If Task 1 finds a contract mismatch, implementation stops at design and the mismatch is reported to the v1-01 owner.

## Architecture and Decisions

- **Module layout (all new code imports inward).** Pure contracts and algorithms go in `src/knot_base/domain/`: `vault.py` (inventory, diagnostics), `markdown.py` (IR), `manifest.py` (structural manifest and codec), `links.py` (link/asset findings), `identity_report.py` (identity findings and drafts), `incremental.py` (diffs), `limits.py` (bounded constants). Orchestration goes in `src/knot_base/application/`: `inventory.py`, `structure.py`, `links_report.py`, `identity_plan.py`, `source_import.py`. Edge adapters go in `src/knot_base/adapters/` (new package): `vault_scan.py`, `markdown_parser.py`, `structural_store.py`, `derived_store.py`, `source_store.py`, `importers.py`. Linux-specific read-only helpers go in `src/knot_base/runtime/`: `safe_walk.py`, `git_state.py`.
- **No new runtime dependency, no SQLite.** Obsidian Markdown is parsed by a bounded, hand-written stdlib scanner; YAML frontmatter uses a strict documented subset parser that never resolves anchors/aliases/tags and never re-serializes the original. Unsupported YAML constructs stop property extraction with a diagnostic while the raw frontmatter bytes are preserved. PyYAML, markdown-it-py, Docling and MarkItDown are not admitted by this plan unless Task 18's separate gate passes.
- **Raw bytes are authoritative.** The parser never normalizes CRLF, whitespace, table alignment, escapes or frontmatter quoting. Every structural node points at a half-open UTF-8 byte span; the coverage report proves every byte of the note belongs to a top-level region (frontmatter or block) exactly once.
- **One structural model.** v1-02 consumes v1-01's `SourceSpan`, `StructuralNode`, `DocumentTree`, `DocumentTreeEdge`, `AssetHash`, `derive_structural_node_id`, `detect_newline_style`, `DOCUMENT_SCHEMA_VERSION = 1` and `MAX_HEADING_DEPTH = 64` unchanged. It does not define a second tree or write structural IDs into Markdown.
- **Node identity policy.** Keep the v1-01 derivation, including the parent ID. Editing the full-document root hash can change every descendant ID. `NodeLocator` matches equivalent content across versions; only identical IDs with identical artifact-relevant data are reusable by ID. Rebuild the full tree when fewer than 70% of old locators match unambiguously or the heading skeleton changes.
- **Derived artifacts only under XDG.** Only `knot_base.adapters.derived_store` may perform raw filesystem writes. `bootstrap.py` validates XDG/vault separation, binds the store to a guarded derived root, and supplies ports to use cases. The store never receives a vault path. Immutable payloads use content keys; a per-checkout publication pointer advances only after verification. No timestamps or absolute paths are serialized.
- **Inventory rules.** Default excludes: `.git`, `.obsidian`, `.trash`, `node_modules`, `.venv`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.hypothesis`, `build`, `dist`, `.idea`, `.vscode`. Users may add relative excluded directories through `vault.exclude` and opt into `.obsidian` metadata via `vault.include_obsidian`; unknown config keys still fail. `.knowledge/` is inventoried as canonical metadata, never parsed as a note. Symlinks, special files, multiply-linked files, cross-device files and non-UTF-8 names are reported and never followed.
- **Determinism.** Paths sort by Unicode code point; manifests use sorted keys, explicit schema versions and LF/UTF-8 JSON. An injected `UuidFactory` keeps tests deterministic; production reuses persisted UUID choices only on the same validated checkout and revision.
- **Git safety.** `runtime/git_state.py` runs bounded read-only Git queries with `GIT_OPTIONAL_LOCKS=0` and no shell. Before publishing, revalidate the checkout and relevant bytes; changed bases or intersecting dirt prevent draft publication. Incomplete Git status cannot establish that a checkout is clean. Successful checks describe the observed revision and grant no approval.
- **External sources are inert.** Markdown/HTML/text import preserves the original bytes as a content-addressed source, converts only with a bounded stdlib converter, drops active content with explicit diagnostics, never fetches referenced resources and never executes scripts. PDF/DOCX remains `UNAVAILABLE` unless Task 18's license/fidelity gate passes.
- **Plan-number conflict.** As recorded in Requirements Reconciliation, apply belongs to v1-05 per the current roadmap; v1-02 emits drafts only.

## Phase Index

1. [Phase 1: Preflight and inventory foundation](phase-01-preflight-and-inventory.md) — Tasks 1–5
2. [Phase 2: Obsidian Markdown intermediate representation](phase-02-markdown-ir.md) — Tasks 6–9
3. [Phase 3: Structural tree and manifests](phase-03-structure-and-manifests.md) — Tasks 10–12
4. [Phase 4: Links, assets and identity](phase-04-links-assets-and-identity.md) — Tasks 13–15
5. [Phase 5: Source staging and import adapters](phase-05-source-staging-and-import.md) — Tasks 16–18
6. [Phase 6: Incremental discovery and concurrency safety](phase-06-incremental-and-concurrency.md) — Tasks 19–21
7. [Phase 7: CLI, documentation and acceptance](phase-07-cli-docs-and-acceptance.md) — Tasks 22–25

## Cross-Phase Dependencies

- Task 2 defines the inventory/diagnostic values used by Tasks 3, 4, 13–15, 19 and 22.
- Task 3 depends on Task 1's verified `safe_read`/`identify_vault` contracts and Task 2's rules; Task 4 depends on Tasks 2 and 3.
- Task 5 depends on Task 1's `test_write_boundary.py` and must land before Task 12 implements the writer.
- Task 6 defines the IR used by Tasks 7–12, 17 and 22; Task 8 consumes Task 7's body boundary, and both feed Task 9.
- Task 10 depends on Tasks 6–9 and v1-01 `structure.py`; Task 11 depends on Task 10; Task 12 depends on Tasks 5, 10 and 11.
- Task 13 depends on Tasks 6–9 and v1-01 `identity.py`; Task 14 depends on Tasks 4 and 13; Task 15 depends on Tasks 2, 4, 7, 12 and v1-01 `NoteId`.
- Task 16 extends the store created in Task 12 and implements v1-01 `SourceStore`/`SourceRef`; Task 17 depends on Tasks 6–9 and 16; Task 18 depends on Tasks 16–17 and the dependency gate.
- Task 19 depends on Tasks 4, 12, 14 and 15; Task 20 depends on Tasks 4, 15 and 19; Task 21 depends on Tasks 12, 16 and 19.
- Task 22 depends on Tasks 4, 12, 14, 15, 17–21 and seeds the rich fixture before CLI verification. Task 23 uses Task 22's CLI and fixture for docs; Task 24 runs end-to-end acceptance after Task 23; Task 25 depends on Task 24.

## Tasks

### Phase 1: Preflight and inventory foundation

- [x] Task 1: Reconcile the v1-01 retrofit and record the preflight gate ([details](phase-01-preflight-and-inventory.md#task-1-reconcile-the-v1-01-retrofit-and-record-the-preflight-gate))
- [x] Task 2: Define vault inventory and diagnostic contracts ([details](phase-01-preflight-and-inventory.md#task-2-define-vault-inventory-and-diagnostic-contracts)) (depends on 1)
- [x] Task 3: Implement the guarded read-only vault walker ([details](phase-01-preflight-and-inventory.md#task-3-implement-the-guarded-read-only-vault-walker)) (depends on 1, 2)
- [x] Task 4: Deliver the vault inventory use case and inspect command ([details](phase-01-preflight-and-inventory.md#task-4-deliver-the-vault-inventory-use-case-and-inspect-command)) (depends on 2, 3)
- [x] Task 5: Extend the architecture guard for derived XDG stores ([details](phase-01-preflight-and-inventory.md#task-5-extend-the-architecture-guard-for-derived-xdg-stores)) (depends on 1)

### Phase 2: Obsidian Markdown intermediate representation

- [x] Task 6: Define the Markdown IR and parser contracts ([details](phase-02-markdown-ir.md#task-6-define-the-markdown-ir-and-parser-contracts)) (depends on 2, 5)
- [x] Task 7: Implement the bounded frontmatter parser ([details](phase-02-markdown-ir.md#task-7-implement-the-bounded-frontmatter-parser)) (depends on 6)
- [x] Task 8: Implement the block scanner ([details](phase-02-markdown-ir.md#task-8-implement-the-block-scanner)) (depends on 6, 7)
- [x] Task 9: Extract inline references and source coverage ([details](phase-02-markdown-ir.md#task-9-extract-inline-references-and-source-coverage)) (depends on 6, 7, 8)

### Phase 3: Structural tree and manifests

- [x] Task 10: Build DocumentTree from the Markdown IR ([details](phase-03-structure-and-manifests.md#task-10-build-documenttree-from-the-markdown-ir)) (depends on 6, 8, 9)
- [x] Task 11: Add node locators and incremental invalidation ([details](phase-03-structure-and-manifests.md#task-11-add-node-locators-and-incremental-invalidation)) (depends on 10)
- [x] Task 12: Persist versioned structural manifests and snapshots ([details](phase-03-structure-and-manifests.md#task-12-persist-versioned-structural-manifests-and-snapshots)) (depends on 5, 10, 11)

### Phase 4: Links, assets and identity

- [x] Task 13: Resolve wikilinks embeds and anchors ([details](phase-04-links-assets-and-identity.md#task-13-resolve-wikilinks-embeds-and-anchors)) (depends on 6, 7, 8, 9)
- [x] Task 14: Report asset ownership and vault link diagnostics ([details](phase-04-links-assets-and-identity.md#task-14-report-asset-ownership-and-vault-link-diagnostics)) (depends on 4, 13)
- [x] Task 15: Classify note identity and emit migration drafts ([details](phase-04-links-assets-and-identity.md#task-15-classify-note-identity-and-emit-migration-drafts)) (depends on 2, 4, 7, 12)

### Phase 5: Source staging and import adapters

- [x] Task 16: Implement the local source store ([details](phase-05-source-staging-and-import.md#task-16-implement-the-local-source-store)) (depends on 12)
- [x] Task 17: Implement Markdown HTML and text import ([details](phase-05-source-staging-and-import.md#task-17-implement-markdown-html-and-text-import)) (depends on 6, 7, 8, 9, 16)
- [x] Task 18: Gate optional PDF and DOCX adapters ([details](phase-05-source-staging-and-import.md#task-18-gate-optional-pdf-and-docx-adapters)) (depends on 16, 17)

### Phase 6: Incremental discovery and concurrency safety

- [x] Task 19: Add change detection and incremental scan planning ([details](phase-06-incremental-and-concurrency.md#task-19-add-change-detection-and-incremental-scan-planning)) (depends on 4, 12, 14, 15)
- [x] Task 20: Guard against dirty Git and concurrent vault changes ([details](phase-06-incremental-and-concurrency.md#task-20-guard-against-dirty-git-and-concurrent-vault-changes)) (depends on 4, 15, 19)
- [x] Task 21: Harden derived cache lifecycle and recovery ([details](phase-06-incremental-and-concurrency.md#task-21-harden-derived-cache-lifecycle-and-recovery)) (depends on 12, 16, 19)

### Phase 7: CLI, documentation and acceptance

- [x] Task 22: Complete the CLI surface and JSON schemas ([details](phase-07-cli-docs-and-acceptance.md#task-22-complete-the-cli-surface-and-json-schemas)) (depends on 4, 12, 14, 15, 17–21)
- [x] Task 23: Update architecture docs ADRs and the threat model ([details](phase-07-cli-docs-and-acceptance.md#task-23-update-architecture-docs-adrs-and-the-threat-model)) (depends on 1–22)
- [x] Task 24: Add end-to-end acceptance tests and the offline demonstration ([details](phase-07-cli-docs-and-acceptance.md#task-24-add-end-to-end-acceptance-tests-and-the-offline-demonstration)) (depends on 23)
- [x] Task 25: Run final verification and record the v1-03 handoff ([details](phase-07-cli-docs-and-acceptance.md#task-25-run-final-verification-and-record-the-v1-03-handoff)) (depends on 24)

## Commit Plan

- **Commit 1** (after Tasks 1–5): `feat: add read-only vault inventory and derived-store boundaries`
- **Commit 2** (after Tasks 6–9): `feat: parse Obsidian Markdown into a lossless intermediate representation`
- **Commit 3** (after Tasks 10–12): `feat: build derived document trees and structural manifests`
- **Commit 4** (after Tasks 13–15): `feat: resolve vault links and draft identity migrations`
- **Commit 5** (after Tasks 16–18): `feat: stage local sources and import text formats`
- **Commit 6** (after Tasks 19–21): `feat: make vault scans incremental and concurrency-safe`
- **Commit 7** (after Tasks 22–25): `feat: complete the vault ingestion CLI and acceptance evidence`

Every commit stays local on `main`; no branch, worktree, PR or push is created.

## Definition of Done

- `docs/v1-01-existing-plan-and-implementation-retrofit.md` exists with a per-contract PASS/PARTIAL/NOT RUN table and the preflight re-run results; no v1-02 task starts before it exists.
- Repeated inventory and structural scans over the same unchanged vault produce byte-identical manifests, change no vault file, and create no Git index change.
- The bilingual Russian+English fixture parses into a valid `DocumentTree` and a versioned structural manifest; every node has the owning note UUID, a valid UTF-8 byte span and a recoverable original slice; parent/sibling lookup is correct.
- Tables (including escaped pipes, alignment and numeric cells), formulas, fenced code, Mermaid, images, callouts, citations, block IDs, frontmatter and CRLF bytes are preserved exactly and covered by golden tests.
- Renaming a note path or changing an unrelated note does not change any canonical UUID; structural IDs invalidate only per the documented locator/fallback policy.
- Identity findings use stable codes and source locations when available. Only unambiguous, safely located edits receive inert UUIDv4 drafts under XDG after base validation. No draft applies; no `ChangeSet` or `ChangeApplier` path is reachable from v1-02.
- HTML import drops active content with explicit diagnostics and never fetches; PDF/DOCX either passes the license/fidelity gate or returns an explicit `UNAVAILABLE` refusal with no partial Markdown.
- Incremental scans reuse unchanged manifests, invalidate notes whose bytes or referenced assets changed, resume after interruption and never duplicate a staged source.
- Dirty Git worktrees and concurrent file changes are detected before drafts are written and return `STALE_REVISION` without reset/clean or data loss.
- Ruff, strict mypy, unit/property/architecture/integration tests and the offline `ci/check-v1-02.sh` demonstration pass; the qualified wheelhouse/network-namespace gates are recorded as PASS or NOT RUN with exact commands, never asserted without evidence.
- Architecture, ADR, threat-model and vault-format documentation agree with the implemented contracts; the v1-03 handoff names the exact boundary for graph/provenance work.

## Blocking Open Questions

None for local implementation after Task 1. Two external conditions are explicitly **not** blocking design but can change scope evidence:

- The operator-provisioned wheelhouse and network-isolated CI run remain unavailable; they are release gates, not implementation gates.
- PDF/DOCX adoption is conditional on Task 18's license/fidelity gate. If the gate cannot be satisfied offline, the documented refusal path is the accepted deliverable and the feature stays `UNAVAILABLE`.


## Verification Evidence (2026-12-07)

| Area | Result | Evidence |
|---|---|---|
| Local test suite | PASS | `TMPDIR=/tmp/opencode .venv/bin/python -m pytest -q --basetemp=/tmp/opencode/kb-fix8` → `427 passed, 2 skipped` |
| Ruff lint and format | PASS | `ruff check src tests tools`; `ruff format --check src tests tools` → 129 files formatted |
| Strict mypy | PASS | `mypy` → no issues in 56 source files |
| Wheel build | PASS | `python -m build --no-isolation --outdir /tmp/opencode/dist-v1-02` produced sdist and wheel |
| Offline demonstration | PASS | `bash ci/check-v1-02.sh` → `v1-02 offline demonstration: OK` |
| Fixture immutability | PASS | acceptance + demo hash checks; vault bytes unchanged |
| Docs and ADR consistency | PASS | `tests/integration/test_docs_consistency.py` |
| Qualified wheelhouse gate | NOT RUN | `tools/check_dependencies.py --phase artifacts ...`; no operator wheelhouse |
| Network-isolated CI gate | NOT RUN | `unshare --user --map-root-user --net -- bash ci/check-linux.sh ...`; not attempted locally |
| SQLite/FTS5 | NOT ADOPTED | `kb doctor --json` reports `fts5: NOT_ADOPTED` |
| PDF/DOCX | DEFERRED | `docs/source-adapter-qualification.md` records `Decision: DEFER`; runtime refuses with `UNAVAILABLE` |
| Git state | PASS | `git symbolic-ref --short HEAD` → `main`; no branch/worktree/PR/push created |

Roadmap milestone v1-02 is left unchecked until the owner accepts this evidence. The
qualified release gates above remain NOT RUN, not PASS.
