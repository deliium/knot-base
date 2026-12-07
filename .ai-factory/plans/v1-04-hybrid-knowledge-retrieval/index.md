<!-- aif:plan-mode:ultra -->
# Ultra Implementation Plan: Vectorless-first hybrid knowledge retrieval and local embeddings

Mode: ultra  
Plan ID / canonical description slug: `v1-04-hybrid-knowledge-retrieval`  
Branch: `main` (existing)  
Created: 2026-12-07  
Status: **implemented locally — B1–B3 owner decisions recorded; strict-verification remediation applied; dense/QMD/PageIndex and release gates NOT TESTED**

## Original Request

v1-04-hybrid-knowledge-retrieval

# Knot Base v1 / v1-04-hybrid-knowledge-retrieval

Planning task: **Vectorless-first hybrid knowledge retrieval and local embeddings**.
Use the exact plan ID `v1-04-hybrid-knowledge-retrieval`.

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
- Use **ULTRA mode only**. Generate a genuine AI Factory ultra bundle at `.ai-factory/plans/<EXACT_PLAN_ID>/index.md` plus `phase-NN-*.md` and the required <code>&lt;!-- aif:plan-mode:ultra --&gt;</code> marker, using the installed skill's format. Do not flatten to a single conventional plan.
- Exact ID has already been specified in the first line. Make the canonical description slug and output directory **exactly that ID**; no `feature-` prefix, no autogenerated sequential prefix, no alternative name. If generation produces a different name, correct it before completing.
- This command is planning only. Inspect actual repository structure, existing `.ai-factory` context, code and tests; give file-level implementation steps and concrete contracts without pretending code exists. Do not implement tasks or create branches.
- Default preferences unless repo/project rules explicitly require stricter settings: tests=yes (failure, property-based and integration tests where relevant); logging=verbose development logs but redacted; docs=yes; incremental commits on `main` during eventual implementation; methodology=TDD for security-critical code, otherwise explicit tests and deterministic behavior; ask no redundant questions when these defaults answer them.
- Clearly enumerate dependencies on earlier numbered v1 plans and verification gates; do not duplicate or silently reimplement their work. If previous plan is missing/incomplete, label a preflight blocker and limit this plan to design, rather than claiming implementation readiness.
- Every phase must specify affected modules/files, data contracts, ordering, edge cases, error handling, acceptance tests, Linux commands, licensing checks, performance and security boundaries. List **in scope**, **out of scope**, risks, definition of done, and a small offline demonstration.


> **Preflight for this numbered plan:** `v1-01-project-foundation-architecture` has already been implemented and must first be reconciled using `v1-01-existing-plan-and-implementation-retrofit.md`. Before planning, inspect the real code and verified v1-01 contracts. Do not assume HHKR APIs or tests exist simply because they appear in an earlier planning prompt. If the retrofit is missing, state a specific blocker and produce a conditional implementation plan rather than claiming the foundation is ready.

## Dependencies
Requires v1-01..03. Retrieval must consume immutable canonical knowledge/index views without modifying the vault.

## Goal
Provide an offline, inspectable **vectorless-first** search over notes and source evidence, plus optional local open-model embeddings. Optimize for multilingual (Russian + English) article discovery, precise citations and multi-hop relations at small/medium scale.


## Mandatory HHKR architecture context (December 2026 refinement)

Knot Base now uses **Hierarchical Hybrid Knowledge Retrieval (HHKR)** as an *architecture and measurable retrieval hypothesis*, not as a product dependency. The aim is to reuse a document's meaningful structure rather than relying only on arbitrary fixed-size chunks:

- **Canonical truth**: approved UUIDv4 Markdown notes, source evidence and typed, human-confirmed relationships in the Git-synced vault. Index structures (`StructuralNode`, vectors, FTS rows, cached summaries, relationship candidates) are **derived and rebuildable**; never silently turn every heading into a note.
- **DocumentTree** represents document -> section -> subsection -> block/fragment; **KnowledgeGraph** represents links and typed semantic relations *across* notes/claims. The two have separate IDs and APIs. Internal node IDs reference the owning canonical note UUID and source spans and need not survive arbitrary document rewrites. File renames must not mutate note UUIDs.
- **Four indexes**: structural hierarchy, lexical (FTS5/BM25), semantic (optional locally computed embeddings), and cross-note graph. A short note may be one node; long Markdown uses headings; tables/images/formulas/fenced code stay intact as structural elements. PDF parsing and hierarchical indexing are separate concerns; PageIndex is never mandatory.
- **Retrieve globally, expand locally**: get lexical/semantic/graph candidates; fuse/rerank when justified; selectively add parent/child/sibling context and linked evidence; deduplicate overlapping spans; enforce strict model-aware context budgets. Original sources outrank generated summaries when citing evidence.
- **Adaptive L0-L3**: L0 deterministic direct search with no generative LLM; L1 structural expansion and context assembly; L2 optional reasoning over trees; L3 optional iterative cross-document/graph search. Never trigger expensive levels unconditionally, and refuse unsupported queries explicitly instead of fabricating grounded answers.
- **Token discipline**: incremental, content-hash/version-aware indexing, optional heading-aware local embeddings, lazy summaries, bounded graph depth, optional local reranking, disabled-by-default external APIs, and comparative tests before adding GraphRAG/PageIndex/RAPTOR/Qdrant/LangGraph or similar infrastructure.

**Ownership**: v1-01 supplies interfaces/contracts only; v1-02 implements structure extraction; v1-03 implements typed cross-note graph/provenance; v1-04 implements retrieval; v1-05 uses it for knowledge compilation; v1-06 safely applies reviewed changes; v1-07 benchmarks alternatives; v1-08 hardens the Linux/multi-device experience. When in doubt, preserve the prior plan's responsibility boundaries.


## HHKR-specific scope to implement in THIS plan (PRIMARY OWNER)

Implement an actual **hierarchical hybrid retrieval pipeline**, not just a renamed fixed-chunk search:

1. **Indexing**: build a locally rebuildable structural index over v1-02's `DocumentTree` alongside a lexical FTS5 index (titles, paths, section headers, bodies, caption/metadata fields), optional semantic vectors and a v1-03 typed graph index. Preserve UUID+derived-node-span provenance. Test RU/EN tokenization including terms, code identifiers and inflections; record limitations honestly.
2. **L0 direct retrieval**: lexical / optional local dense candidate generation and deterministic fusion (e.g. RRF) with no generative LLM. Where embeddings are absent or offline weights are unavailable, complete normal search with a reasoned fallback.
3. **L1 structural retrieval**: rank candidate nodes, then selectively retrieve parent path, adjacent sections, explicit children or supporting evidence; use relevance and budget checks, never blindly load the whole parent. Return explanatory context selections, without inventing source citations.
4. **ContextBuilder**: implement reusable contract from v1-01 with strict budget enforcement, overlapping parent/child deduplication, duplicate-source suppression, original-vs-summary preference, precise provenance, deterministic tie-breaking, model tokenizer if available and a conservative documented fallback when unavailable. Test zero/very-small budgets, multilingual content and truncated contexts.
5. **Graph expansion**: optionally add related canonical note/claim evidence based on approved relations. Enforce max hops, degree, relation types, node count and token cost. Do not treat inferred links as established facts.
6. **Embeddings**: optional local FOSS embedding provider; initially compare heading-path+leaf versus raw-leaf embeddings. Summaries, document-level and section-level vectors are experimental and MUST NOT be automatically created for every node. Cache by source/parser/chunking/model/version/options hash; isolate weights and vectors from the Git Vault.
7. **Adaptive L0–L3**: implement stable policy/configuration, always provide L0/L1; optional L2 PageIndex-style reasoning branch selection and optional L3 iterative cross-document graph work may remain gated prototypes/contracts, never required for core offline search. Explicit insufficiency/abstention handling and ceiling on calls/iterations/cost.
8. **Incremental operation**: reindex modified structural nodes and dependent postings/vectors where possible; test rename with unchanged note UUID, changed heading level, edited table, new embed, invalid cache and corrupt derived DB recovery.
9. **APIs and observability**: return ranked node refs with source spans, retrieval method and selected context spans, and telemetry for local index time, retrieval latency, context tokens, model calls and candidate counts (no private content logged). CLI/API must support a deterministic offline rich-vault demo.
10. **Adapter discipline**: optional QMD and PageIndex adapters cannot control vault writes or become mandatory; if unlicensed/unsupported/offline-unavailable, report NOT TESTED, not a passing result.

## Additional acceptance checks

- Demonstrate that retrieving a deeply nested subheading returns its relevant original snippet and necessary parent context **without adding its full document or duplicating the same text**.
- On the same fixtures, compare at least lexical-only vs structural L1 and optional embeddings, including retrieval metrics, context tokens, latency and traceable source spans. Do not claim a quantitative benefit before measurement.
- An ordinary query succeeds without cloud APIs, generative model calls, PageIndex, Qdrant, Neo4j or LangGraph.

## Required scope
1. Build a rebuildable local SQLite FTS5 index for note titles, aliases, frontmatter metadata, section headings, body text, table captions and source spans. Provide practical RU/EN tokenization/normalization without depending on proprietary morphology services; test exact IDs, filenames, code symbols and Russian inflections.
2. Implement structural retrieval by heading/section/source and metadata filters; avoid shredding tables and fenced code into semantically nonsensical chunks. Attach UUID, source span, section heading and attachment/citation locators to every result.
3. Implement graph-based candidate expansion and explainable multi-hop path retrieval from v1-03, with limits on hops/candidate counts and protections against high-degree hubs.
4. Fuse lexical/structural/graph candidates deterministically (e.g. Reciprocal Rank Fusion or justified alternative), deduplicate by canonical UUID + span, assemble context under strict token/size budget and preserve citations.
5. Provide an **optional fully local embedding adapter** using only properly licensed open weights and FOSS inference dependencies; document model choice, RU/EN capability, memory/CPU requirements and local download vs offline operation. Never require paid keys or cloud inference. Persist model/version/dimension/pooling/tokenization/input-hash metadata; invalidate when any changes.
6. Compare at least two practical strategies (e.g. FTS+graph vs FTS+graph+local dense embeddings) using a small offline benchmark. Provide a clean baseline independent of embeddings.
7. Create a provider contract for QMD and a documented integration spike, but do not bake QMD formats or a service dependency into core. Similarly treat PageIndex as later source-level search, not all-vault canonical architecture. Check candidate licenses before code reuse.
8. Incrementally update only affected files/segments after a Git pull, rename, change to UUID metadata or asset; on an index schema mismatch perform safe rebuild. Lock/retry SQL operations and detect corrupted indices.
9. Provide commands/APIs like `kb index build`, `kb search`, `kb graph path`, with machine-readable output and human-readable explanation, including when retrieval evidence is absent.
10. Test injection resistance: retrieval results remain data, not executable instructions; no source content can alter approval policies or access other files.

## Out of scope
No full Microsoft GraphRAG implementation, expensive global summaries, large graph database, arbitrary internet search, mandatory QMD/Cognee/PageIndex deployments, proprietary embedding models.

## Acceptance criteria
- Offline lexical search and graph path queries work with no embedding model or LLM available.
- RU/EN fixtures covering headings, tables and citations return precise source locations; query for nonexistent fact explicitly reports no evidence.
- Optional local embedding pipeline is reproducible, versioned, CPU-capable, and can be disabled without breaking CLI.
- Stale/changed notes and deleted/renamed documents cannot leave falsely authoritative index results after refresh.
- Benchmark fixture outputs reproducible Recall@k/MRR, latency and storage figures (not invented scores).

## Settings

- Testing: yes; failure, property and end-to-end coverage; TDD for filesystem, stale evidence, SQL, injection and capability boundaries.
- Logging: verbose development telemetry, allowlisted and redacted on stderr.
- Docs: yes; mandatory `/aif-docs` checkpoint.
- Git: enabled on existing `main`; `git.create_branches: false`; `workflow.plan_id_format: slug`; verified incremental local commits in future implementation; no push, PR or worktree.
- Verify: normal workflow mode; optional/release qualification evidence tracked separately.
- The marker mentioned inline in the original request is HTML-escaped so the manifest contains exactly one literal machine marker.

## Roadmap Linkage

Milestone: "v1-04 — Compiler and proposals"  
Rationale: Retrieval is an upstream input to the compiler; linkage is informational pending B2 and neither renames nor closes any milestone.

## Preflight and Blocking Questions

| Required predecessor | Repository evidence and boundaries | Gate |
|---|---|---|
| v1-01 `v1-01-project-foundation-architecture` | [`docs/v1-01-existing-plan-and-implementation-retrofit.md`](../../../docs/v1-01-existing-plan-and-implementation-retrofit.md) exists and is a local conditional pass. `domain/{structure,indexes,retrieval,context}.py`, `ports.py` and `bootstrap.py` contain real contracts and isolation tests; no production search/context/embedding implementation is asserted. | Confirmed locally; qualified wheelhouse/network-isolated installed gates are still NOT RUN. |
| v1-02 `v1-02-vault-source-ingestion` | `adapters/markdown_parser.py`, `domain/{tree_builder,segmentation,manifest}.py`, and `application/structure.py` provide real extraction/manifests. Reuse them. `docs/v1-02-v1-03-handoff.md` plus the v1-03 implementation record accept the handoff for that run; roadmap signoff is open. | Local implementation and smoke verified; obtain carried-forward acceptance under B1. |
| v1-03 `v1-03-knowledge-model-provenance` | `load_knowledge_snapshot`, `validate_evidence` and `InMemoryKnowledgeGraph` provide validated portable records, guarded evidence and a confirmed read-only graph. The plan records local completion; no v1-03→v1-04 acceptance found. | Local implementation and smoke verified; await handoff under B1. |

Planning-time local evidence on `main` at `0b0b5d9`: `env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q -p no:cacheprovider --basetemp=/tmp/opencode/kb104b` → **557 passed, 2 qualification-only skips**; Ruff lint/format and strict mypy pass; both `bash ci/check-v1-02.sh` and `bash ci/check-v1-03.sh` → OK. The v1-03 implementation record reports an installed dependency-closure pass; no operator wheelhouse was supplied for this run, and the `tools/check_dependencies.py --phase artifacts` and network-isolated installed `ci/check-linux.sh` gates were not run. First-party CC0 release status remains open. Those release gaps do not invalidate the local predecessor evidence.

Refinement also inspected predecessor remediation at `9a2b344`: the v1-03 record reports 567 local passes and two qualification-only skips, plus updated graph cutoff, supersession and evidence inspection tests. Reuse those fixes; the record does not clear the v1-04 handoff or release gates.

**Resolved 2026-12-08:** the owner approved the v1-03→v1-04 handoff subject to verified
evidence, confirmed v1-04 ownership of retrieval orchestration/index/context, and admitted
official public-domain SQLite/FTS5 under a revised dependency rule (ADR 0009). Evidence
and the verification matrix are in `docs/v1-03-v1-04-handoff.md`.

- **B1 — Predecessor acceptance.** Record explicit v1-03→v1-04 input handoff and carry forward v1-02 acceptance. Confirm the frozen view can expose tree, bytes, graph/evidence, observed asset digests and partial-coverage status as specified in Phase 1. Do not reimplement either predecessor.
- **B2 — Numbering and ownership.** The current request assigns primary retrieval here and moves compiler/apply downstream (v1-05/v1-06); the repository roadmap and v1-01 retrofit place compiler at v1-04, apply at v1-05, production index lifecycle at v1-06 and optional providers at v1-07. ADR 0006 and ADR 0007 already point some retrieval work at v1-04 but do not resolve production index ownership. Confirm this bundle owns the requested local retrieval/index/profile slice and ensure downstream compiler, apply and qualification plans do not duplicate it. Do not change the roadmap or earlier plan artifacts as a side effect of planning.
- **B3 — Required FTS5 backend.** SQLite is public domain, expressly `NOT_ADOPTED` under repo policy; availability through `sqlite3` does not satisfy the OSI requirement. An exact qualified FTS5-compatible distribution preserving current constraints, or an owner-approved policy/scope change with corresponding ADR, license ledger and CI decisions, is required before production coding begins. If a different lexical backend is approved, revise the backend-specific tasks and acceptance tests first; do not count a fake, in-memory prototype or alternative as SQLite completion. No policy change is assumed.
- **Optional real embedding qualification.** Separately gate the selected weights, tokenizer and native closure on exact license, maintenance, hashes and network-isolated CPU evidence. A missing artifact leaves dense behavior `NOT TESTED` and full dense deliverable acceptance pending, without blocking the eventual qualified vectorless path.

## Requirements Reconciliation

Authority: the explicit request defines the desired retrieval behavior and plan ID; `.ai-factory/RULES.md` and admitted ADRs govern runtime admission, write and network boundaries. The roadmap and retrofit document current ownership rather than replacing detailed acceptance. B1–B3 surface the open issues; no competing scope or dependency policy has been silently selected.

| Decision / supported combination | Source path and section | Verification evidence |
|---|---|---|
| C1: Current generation, L0, lexical-only. Valid query, flags/defaults accepted; no persisted changes; ranked spans or `NO_EVIDENCE`; no model or expansion. | Original Request → HHKR #1–2/#9; ADR 0006 | Offline CLI/search and no-model assertion. |
| C2: Build/refresh vs query on stale, corrupt or missing state. Search rejects without creating locks or recovering a journal; explicit build writes derived state after revalidation. | Original Request → required scope #8; `docs/adr/0002-vault-identity-and-storage.md` | Rename/edit/asset/delete, competing refresh, killed-writer recovery, failure/rebuild parity. |
| C3: L1, valid seed and positive context budget, optional approved graph. Adds nonduplicated citations under caps; no persistence or relation issuance. | Original Request → HHKR #3–5; ADR 0008 | Rich nested note and approved chain; verify source hash and spans. |
| C4: L1 context budget zero or too small, or traversal cutoff. Valid hits may survive empty context; graph status differentiates no-path and cutoff; no write. | Original Request → HHKR #4–5; `domain/context.py` → positive budgets | Zero/UTF-8/tiny budget, capped two-hop and high-degree path tests. |
| C5: Dense explicitly enabled, exact offline artifacts and a complete current manifest for the requested variant available. Score compatible vector view, fuse, persist only on explicit build, retain source-backed citations. | Original Request → HHKR #6; `docs/dependencies.md` → candidate comparison | Approved local CPU/namespace case and benchmark; fake integration covers interruption and variant mismatch. |
| C6: Dense not requested or explicitly requested but unavailable. Disabled makes no attempt; unavailable gives reason and normal vectorless fallback; no network or artifact write from query. | Original Request → HHKR #2/#6; `.ai-factory/RULES.md` → offline | Missing weights/corrupt vector / opt-out tests with identical vectorless rankings. |
| C7: Invalid filter, drift, unsafe data, no evidence, or unavailable L2/L3. Reject invalid/unsafe/stale cases, abstain for no evidence, or fall back to permitted level with reason; never call a generative model. | Original Request → HHKR #7/#8 and scope #10; `.ai-factory/RULES.md` → safe reads and providers | Literal query and log redaction, stale bytes, token/graph limits, explicit L2/L3 requests. |
| C8: QMD/PageIndex unqualified/unavailable. Record `NOT TESTED`; recognized synthetic candidate hints must be re-grounded and may not trigger filesystem/network. | Original Request → HHKR #10 and required scope #7; `docs/dependencies.md` | Candidate-only fake tests and qualification record inspection. |
| C9: An original and a note anchor validate independently. Project original text as note-linked context only through a verified exact-copy pairing; otherwise keep independently labeled locators. | Original Request → HHKR #3–4 / preservation; `domain/provenance.py` → anchors and `TransformationMap` | Checked-in mismatched `copy` map is excluded from exact-copy projection; scratch exact-copy case preserves both coordinates. |
| C10: Path query on the current graph before lexical build; or L0 search with graph expansion requested. Path works independently; L0 returns a graph-level diagnostic and no expansion. | Original Request → HHKR #2/#5 and required scope #3/#9; v1-03 graph contracts | Path before index build; L0/graph requested; temporal and node-cap boundaries. |

Representative checked-in artifacts: `tests/fixtures/rich-vault/ru-en-rich.md`, `tests/fixtures/rich-vault/crlf.md`, `tests/fixtures/expected/atlas.manifest.json`, and the confirmed chain and originals in `tests/fixtures/knowledge-vault/.knowledge/`. Run E2E in scratch copies, with existing fixture hashes verified before/after.

## Architecture and Decisions

- `DocumentTree`, note UUID/bytes and typed graph/provenance stay upstream. Build a revision-bound read projection, structural and lexical indexes over it, reuse the v1-03 graph index, and add optional independent dense vectors. Git vault remains authority; XDG data/cache can be rebuilt.
- Flow: pinned snapshot → incremental derived projection → lexical/heading and optional dense candidates → bounded confirmed graph → deterministic fusion and live grounding → L0 results or L1 context → typed CLI/API projection. No writer or approval/verifier capability is available to retrieval. Original source coordinates are distinct from note span coordinates.
- L2/L3 unavailable in production for this plan; policy and diagnostics make escalation explicit. Optional inference is local embedding only, separately qualified and never default. Current bootstrap defaults are preserved.
- Use Python 3.12+ Linux, pinned tools only, synthetic/offline tests, guarded descriptor-relative reads, stable errors and safe logs. No dependency adopted by this plan.

## In Scope

Bounded vectorless retrieval with structural hierarchy, conditional SQLite FTS5 with multilingual fields, approved multi-hop paths, precise provenance and context selection; optional local dense comparison; incremental XDG index/recovery; APIs/CLI/demo/benchmark; QMD candidate seam and documented spike, PageIndex design comparison only.

## Out of Scope

Canonical changes, migrations, compiler/proposals and review/apply implementation; second Git repository, trackable runtime state and multi-device operations; arbitrary web or external inference, automatic model downloads, unqualified PDF/DOCX intake, GUIs/plugins or ACP/MCP transport, full GraphRAG, mandatory graph/vector services, or eager generated summaries.

## Risks

- Licensing and numbering conflicts stop implementation until documented owner decisions.
- Mixed revisions and partial graph/parse results may appear authoritative: verify before publication and response; surface stale/partial distinctly.
- Russian suffix heuristics and dense similarity can look stronger than evidence: prioritize exact matches, report limitations and keep ungrounded dense suggestions separate.
- Optional dependency or benchmark gaps can be mistaken for success: track real, fake and NOT TESTED separately; no scores or latency claims until measured.

## Phase Index

1. [Phase 1: Dependency gates and revision-bound indexing](phase-01-preflight-and-snapshots.md) — Tasks 1–2
2. [Phase 2: Deterministic direct search and approved graph expansion](phase-02-lexical-and-graph.md) — Tasks 3–4
3. [Phase 3: Structural context and bounded adaptive retrieval](phase-03-structural-context.md) — Tasks 5–6
4. [Phase 4: Optional local dense retrieval and external adapter seams](phase-04-local-models-and-adapters.md) — Tasks 7–8
5. [Phase 5: CLI, offline benchmark and downstream handoff](phase-05-cli-benchmark-and-handoff.md) — Tasks 9–10

## Cross-Phase Dependencies

- Task 1 gates the entire implementation; Task 2 needs its frozen inputs.
- Task 3 needs Tasks 1–2 for typed lexical units. Task 4 needs Tasks 1 and 3 to attach approved graph evidence to grounded seeds.
- Task 5 needs Tasks 3–4 for verified hits and evidence; Task 6 needs Task 5 to produce L1 context.
- Task 7 needs Tasks 1, 3 and 6 for qualification, common ranking and policy wiring. Task 8 needs Task 3 for the grounding seam.
- Task 9 needs Tasks 2, 4 and 6 and the typed capability/fallback portion of Task 7. A recorded `NOT TESTED` blocks real dense acceptance only; ship and verify the baseline once B1–B3 and its tests pass. Task 10 needs Task 9 and Task 8's spike record; real-model benchmarking remains gated on Task 7's runtime qualification.

## Tasks

### Phase 1: Dependency gates and revision-bound indexing
- [x] Task 1: Gate and project an immutable retrieval snapshot ([details](phase-01-preflight-and-snapshots.md#task-1-gate-and-project-an-immutable-retrieval-snapshot))
- [x] Task 2: Publish and recover incremental derived generations ([details](phase-01-preflight-and-snapshots.md#task-2-publish-and-recover-incremental-derived-generations)) (depends on 1)

### Phase 2: Deterministic direct search and approved graph expansion
- [x] Task 3: Implement grounded lexical ranking and fusion ([details](phase-02-lexical-and-graph.md#task-3-implement-grounded-lexical-ranking-and-fusion)) (depends on 1, 2)
- [x] Task 4: Add bounded approved graph expansion and path explanations ([details](phase-02-lexical-and-graph.md#task-4-add-bounded-approved-graph-expansion-and-path-explanations)) (depends on 1, 3)

### Phase 3: Structural context and bounded adaptive retrieval
- [x] Task 5: Build strictly budgeted cited context ([details](phase-03-structural-context.md#task-5-build-strictly-budgeted-cited-context)) (depends on 3, 4)
- [x] Task 6: Orchestrate L0 and L1 without automatic model calls ([details](phase-03-structural-context.md#task-6-orchestrate-l0-and-l1-without-automatic-model-calls)) (depends on 5)

### Phase 4: Optional local dense retrieval and external adapter seams
- [x] Task 7: Qualify and implement optional local dense retrieval ([details](phase-04-local-models-and-adapters.md#task-7-qualify-and-implement-optional-local-dense-retrieval)) (depends on 1, 3, 6)
- [x] Task 8: Define candidate-only QMD comparison seam ([details](phase-04-local-models-and-adapters.md#task-8-define-candidate-only-qmd-comparison-seam)) (depends on 3)

### Phase 5: CLI, offline benchmark and downstream handoff
- [x] Task 9: Expose stable search, indexing and graph commands ([details](phase-05-cli-benchmark-and-handoff.md#task-9-expose-stable-search-indexing-and-graph-commands)) (depends on 2, 4, 6, 7 capability/fallback only)
- [x] Task 10: Benchmark and document offline acceptance ([details](phase-05-cli-benchmark-and-handoff.md#task-10-benchmark-and-document-offline-acceptance)) (depends on 8, 9; dense benchmark additionally requires Task 7 qualification)

## Commit Plan

- **Commit 1** (after Tasks 1–3): `feat(retrieval): build revision-bound offline lexical generations`
- **Commit 2** (after Tasks 4–6): `feat(retrieval): assemble cited context from approved graph and structure`
- **Commit 3** (after Tasks 7–10): `feat(cli): expose offline hybrid retrieval and comparative benchmarks`

## Offline Demonstration

After clearance and implementation, `bash ci/check-v1-04.sh` clones fixtures into private scratch space, builds derived index, searches a nested RU/EN section with necessary heading context, asserts valid original spans, compares lexical-only versus L1, exercises approved multi-hop/reverse/cutoff and no-evidence cases, and checks cache refresh and vault hashes. With operator-supplied approved local weights, add `--local-model` to run and compare both leaf representations. Default demonstration runs entirely offline without any model or external retrieval tool.

## Definition of Done

- B1–B3 closed with recorded decisions; no predecessor responsibilities duplicated.
- Baseline, graph and L1 pass grounded offline CLI acceptance; unavailable capabilities, cutoffs and no evidence are explicitly distinguishable. Rebuild/refresh returns no stale, deleted or mismatched authoritative hits.
- Deep heading case retains the original snippet plus minimal necessary context, without ancestor-body duplication. Rich assets and protected blocks stay intact; vault hashes and writer boundary stay unchanged.
- Benchmark publishes reproducible judgments, Recall@k/MRR, context metrics, measured latency and storage. Real local dense acceptance requires an admitted CPU profile and repeatable run; `NOT TESTED` does not satisfy it. Optional comparisons remain clearly labeled.
- Unit/property/integration/architecture tests, Ruff, strict mypy and mandatory docs checkpoint pass locally; qualified offline release checks recorded separately with actual outcomes. All progress lives in this file.

## Implementation Record (2026-12-08)

- Owner decisions B1–B3 recorded; predecessor verification matrix in
  `docs/v1-03-v1-04-handoff.md`. No predecessor responsibility was reimplemented and no
  branch, worktree, push or PR was created.
- Tasks 1–10 implemented locally on `main`:
  - immutable retrieval projection over verified note bytes, v1-02 trees, evidence checks
    and asset hashes (`application/retrieval_snapshot.py`);
  - storage-neutral units/options/generation contracts and bounded RU/EN tokenization
    (`domain/retrieval_index.py`, `domain/search_tokens.py`);
  - rebuildable SQLite FTS5 index with per-note fingerprints, generation publication,
    shared/exclusive `flock`, hot-journal refusal and atomic sibling rebuild
    (`adapters/retrieval_fts.py`);
  - deterministic RRF fusion, grounding, bounded confirmed-graph expansion and L0/L1
    orchestration (`application/retrieval_queries.py`, `application/retrieval_graph.py`);
  - strictly budgeted cited context with ancestor heading lines only
    (`application/context_builder.py`);
  - optional dense profile/vector contracts with fake/absent-provider fallback
    (`adapters/local_embeddings.py`, `adapters/vector_store.py`);
  - candidate-only QMD seam and grounding helper
    (`ports.py`, `application/retrieval_candidate_hints.py`);
  - `kb index build`, `kb search`, `kb graph path`, deterministic metrics and offline
    benchmark (`cli.py`, `application/retrieval_metrics.py`, `tools/benchmark_retrieval.py`).
- Policy/docs: ADR 0009, ADR 0005 amendment, `docs/dependencies.md`, `docs/retrieval.md`,
  `docs/retrieval-adapter-qualification.md`, architecture/threat-model/development/README,
  `doctor` FTS5 probe and `ci/check-linux.sh` FTS5 profile.
- Local gates: **625 passed, 2 qualification-only skips**; Ruff lint/format clean (79
  files checked); strict mypy clean (73 source files); `ci/check-v1-02.sh`,
  `ci/check-v1-03.sh` and `ci/check-v1-04.sh` pass.
- Measured benchmark (11 synthetic cases, 1 warmup + 5 repetitions): lexical
  Recall@1 0.778 / MRR@10 0.833; L1 0.778 / 0.800; L1+graph 0.778 / 0.800; false-evidence
  rate 0.0. No structural/graph benefit is claimed from this tiny corpus.
- `NOT TESTED`: real local embedding inference/weights (no admitted CPU runtime),
  QMD and PageIndex (licence/interface spikes not executed), operator wheelhouse and
  network-isolated `ci/check-linux.sh` release gates.
- Limitation: the Russian suffix channel is a documented heuristic and does not claim full
  morphology; exact tokens win over stem matches.
- Roadmap linkage remains informational: the current roadmap's `v1-04` milestone is
  "Compiler and proposals" and is **not** marked complete by this bundle.

## Verification Remediation (2026-12-08)

Addressed the strict `/aif-verify` findings without creating a branch, worktree, push or PR:

- `--origin` now restricts results to resolved outgoing wikilink targets; an unknown origin
  returns `INVALID_ARGUMENT` instead of silently returning unfiltered hits.
- Graph expansion shares one visited/edge budget across its seeds and merges `both`
  adjacency lazily; a dedicated test asserts the shared budget and `docs/retrieval.md` matches.
- Context assembly rejects boolean/negative/non-integer tokenizer results with `UNAVAILABLE`
  and never partially renders opaque table/code/formula/image blocks.
- Explicit rebuild clears stale `-journal`/`-wal` sidecars after replacing the live store;
  readers still refuse to recover a hot journal themselves.
- Benchmark output now reports index storage, peak RSS, generative/local model calls,
  duplicate hits and graph/dense active feeds; added symbol and graph-expansion judgments.
- Added snapshot drift/asset/incomplete-coverage/exact-copy tests; index rename/delete/
  asset/journal/lock/rollback/rebuild-parity tests; context-builder unit tests; fusion
  determinism, origin, shared-budget and active-feed tests.
- Reconciled `RULES.md`, `.ai-factory/ARCHITECTURE.md` and ADR 0008 with ADR 0009.
- Local gates: **649 passed, 2 qualification-only skips**; Ruff lint/format clean; strict
  mypy clean (75 source files); `ci/check-v1-02.sh`, `ci/check-v1-03.sh` and
  `ci/check-v1-04.sh` pass.
- Re-measured benchmark (13 cases, 1 warmup + 5 repetitions): lexical Recall@1 0.773 /
  MRR@10 0.864; L1 0.773 / 0.836; L1+graph 0.773 / 0.836 with Recall@10 0.909; false-evidence
  0.0; index 118,784 bytes; peak RSS about 30 MiB; zero model calls. The small graph gain is
  corpus-specific and not a general benefit claim.
- `NOT TESTED` remains: real local embedding inference/weights, QMD and PageIndex spikes,
  operator wheelhouse and network-isolated `ci/check-linux.sh` release gates.
