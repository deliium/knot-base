<!-- aif:plan-mode:ultra -->
# Ultra Implementation Plan: Canonical knowledge model, typed graph and provenance

Mode: ultra
Plan ID: `v1-03-knowledge-model-provenance`
Branch: main
Created: 2026-12-07
Status: implemented locally — verification gaps remediated; artifact/network-isolation gates NOT RUN

## Original Request
v1-03-knowledge-model-provenance

# Knot Base v1 / v1-03-knowledge-model-provenance

Planning task: **Canonical knowledge model, typed graph and provenance**.
Use the exact plan ID `v1-03-knowledge-model-provenance`.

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
Requires foundation (01) and rich source AST/manifests (02). Keep persistent writes behind the plan-06 ChangeSet gate.

## Goal
Define a small, precise **canonical personal encyclopedia model** that supports readable articles as well as individual facts and explicit graph relations. Capture how knowledge was derived, including original source sections, without replacing Markdown with an opaque graph database.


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

1. Define one canonical **note/claim/relation** model with UUIDv4 note IDs, evidence anchors, epistemic status and approval status; keep all structural children and offsets **derived** under the original note UUID. Avoid a canonical `KnowledgeNode` class that silently mixes note identity and index fragments.
2. Make **document tree edges** (parent/child/sibling) distinguishable from **semantic Knowledge Graph edges** (`supports`, `contradicts`, `part_of`, `depends_on`, `derived_from`, etc.). Document structure comes from v1-02; cross-note claims/relations come from accepted Markdown metadata and approved relation records.
3. Graph retrieval primitives must return bounded, provenance-rich **relationship candidates** and explanatory paths; they do not silently commit inferred semantic links or treat high embedding similarity as evidence of a fact.
4. Support **structural source references**: note UUID + node ID + span/anchor + source snapshot or content hash. When a note is restructured, missing or changed anchors become explicitly stale; source-to-output lineage is preserved.
5. Define a portable storage representation for canonical typed relations in readable Markdown/YAML or a small versioned open metadata file under the vault, and derive local SQLite adjacency tables. Do not require the local database to survive a Git clone.
6. Test rename stability, duplicate UUID handling, changing heading anchors, cyclic/cross-references, missing cited images, conflicting claims and invalid evidence; expose clear repair diagnostics rather than mutating the user's vault.

## Additional acceptance checks

- Two trees may have identical headings without aliasing node identity; all semantics resolve via note UUID and evidence.
- Rebuilding graph and structural metadata from a cloned canonical vault preserves confirmed edges and temporal context. Derived similarities never become user-confirmed relations by accident.

## Required scope
1. Define typed models and schema versions for `Note` (UUIDv4, `overview|concept|method|reference|trail|source`), `Source`, `Evidence`, `Claim`, `Relation`, `EntityAlias`, `KnowledgeTrail`, `TransformationMap`, `Decision`, `Policy` and `ProvenanceEvent`. Separate epistemic status from relation type and from whether human approved publication.
2. Specify a source-evidence-claim-note chain: original source URI or vault path, content hash, exact byte/line/section location or robust text anchor, referenced attachments, confidence, attribution and time context; keep references stable across rename and detect invalidated spans after edits.
3. Model graph with UUID-bound typed edges (`supports`, `contradicts`, `depends_on`, `part_of`, `similar_to`, `derived_from`, `supersedes`, etc.), directionality and source evidence, plus `explicit|inferred|verified|rejected` status. Schema must distinguish statement about real-world fact from agent suggestion.
4. Borrow the **idea** of bitemporal/temporal knowledge from Graphiti: `observed_at`, `valid_from`, `valid_until` optional fields, claims conditioned on software version/time, non-destructive supersession and reconciliation workflow.
5. Represent Memex-inspired Knowledge Trails in portable Markdown (a ordered chain with explanation, linked concepts and evidence); do not build a custom viewer.
6. Use readable `[[wikilinks]]` for navigation, and versioned open `.knowledge/` metadata for relations that cannot be expressed by plain wikilinks. Define migration/schema validation, conflict behavior across Git sync and local derived SQLite graph rebuild.
7. Define deterministic entity resolution (UUID, canonical title, aliases, exact link resolution) plus low-confidence candidates to be reviewed, never forced merges from semantic similarity alone.
8. Build local graph adapter for basic adjacency, expansion, typed traversal, path explanation and provenance inspection. Make it rebuildable from canonical vault; no external graph service and no Neo4j requirement.
9. Define knowledge lint errors and reporting: duplicate UUID, dangling links, unsupported relation types, orphan evidence, stale source anchors, invalid timestamps, contradictions, mistaken user-verified labels.
10. Create human-readable fixtures for rich overview + concept + reference table + source + trail; show the exact YAML frontmatter and relation store fields.

## Out of scope
No automated graph extraction from every file, no full GraphRAG community clustering, no production UI, no mandatory graph database, no semantic merge without approval.

## Acceptance criteria
- Graph export/reimport and local rebuild preserve note UUIDs, relations, evidence, dates and epistemic status with no lossy conversion.
- A user can inspect each proposed `inferred` relation and its supporting exact source excerpt; unsupported claims are never auto-marked verified.
- Graph supports an explainable multi-hop path and a 'no path found' result without hallucinating edges.
- Schema migration tests prove cross-device Git merge/conflict cases and retention of original provenance.
- Rich overview articles remain readable in Obsidian even with disabled runtime.

## Settings

- Testing: yes — deterministic unit/property tests, Linux integration and failure coverage.
- Logging: verbose — structured and redacted on stderr.
- Docs: yes — mandatory `/aif-docs` checkpoint.
- Methodology: TDD for input validation, capability separation and guarded access; explicit deterministic checks elsewhere.
- Git: enabled, existing `main` only, incremental local commits, no branches/worktrees/PRs/push. Plan format: slug.

## Roadmap Linkage

Milestone: "v1-03 — Sources and parsing"
Rationale: implement the provenance/source-locator and typed graph portion of v1-03, consuming existing ingestion. This linkage does not mark the broader milestone complete.

## Preflight

| Dependency or gate | Status during planning | Evidence / implementation condition |
|---|---|---|
| v1-01 foundation | Local pass; retrofit present | `.ai-factory/plans/v1-01-project-foundation-architecture/index.md` has Tasks 1–18 checked. `docs/v1-01-existing-plan-and-implementation-retrofit.md` records conditional local pass. Inspected actual `NoteId`, `SourceSpan`, `DocumentTree`, `GraphIndex`/`GraphExtractionProvider`, legacy graph records, and read/review/apply composition. These are graph/provider contracts, not production typed graph or retrieval. |
| v1-02 rich ingestion | Local pass; **owner handoff acceptance recorded 2026-12-07** | `.ai-factory/plans/v1-02-vault-source-ingestion/index.md` has Tasks 1–25 checked and local verification; `docs/v1-02-v1-03-handoff.md` contains the owner acceptance record. Inspected `ObsidianMarkdownParser.parse_document`, `build_document_tree`, `StructuralArtifact`, inventory, link resolution and source staging. The v1-02 roadmap milestone checkbox remains an owner milestone decision, not a handoff blocker. |
| Current checkout (`main`) | Verified locally | `.venv/bin/python -m pytest -q` with dedicated temp base: **427 passed, 2 release-only skips**. `bash ci/check-v1-02.sh` passed; Ruff lint and format passed (129 files formatted); strict mypy passed (56 source files). No dependency/tool was installed. |
| Qualified wheelhouse and network isolation | **NOT RUN**, release gates | No `KB_WHEELHOUSE`. When provisioned, run `.venv/bin/python tools/check_dependencies.py --phase artifacts --platform linux-x86_64-cpython312 --wheelhouse "$KB_WHEELHOUSE"` and `unshare --user --map-root-user --net -- bash ci/check-linux.sh linux-x86_64-cpython312 "$KB_WHEELHOUSE"`. Record actual results; do not interpret local passes as release qualification. |

Before Task 1, record owner acceptance of the v1-02 handoff (or its owner-approved milestone completion), confirm current branch `main`, and rerun the local gates above on the implementation revision. Stop at design if acceptance is missing, a predecessor bundle/retrofit is missing, or a consumed contract or gate fails; route predecessor repairs to that predecessor. PDF/DOCX qualification is deferred upstream and does not block this stdlib graph. The first-party CC0-1.0 release question remains separate.

**Recorded 2026-12-07:** the owner accepted the v1-02 handoff evidence for this implementation run on `main`. This does not mark the v1-02 roadmap milestone complete. Local gates on commit `61e86cf`: 427 passed, 2 release-only skips; Ruff lint/format clean; strict mypy clean (56 files). Qualified wheelhouse/network-isolation gates remain `NOT RUN`.

## Requirements Reconciliation

Authority: Original Request governs product scope; project rules and dependency admission are non-negotiable; `.ai-factory/ROADMAP.md`, the v1-01 index's Numbered v1 Dependency Graph and the retrofit govern existing milestone assignments. Verified code and handoff govern existing API shape.

| Decision / supported combination | Source path and section | Verification evidence |
|---|---|---|
| v1-03 consumes v1-02 inventory, IR, tree, link and inert-import seams; exact ID overrides the old `v1-03-sources-and-parsing` suggestion. | `docs/v1-02-v1-03-handoff.md` — Handed to v1-03 / Next command; Original Request — first line | Tasks 2, 4, 8 use predecessor fixtures and locate by UUID. |
| Apply is always gated; the request and older HHKR ownership table call it v1-06. The current roadmap, dependency graph, retrofit and handoff assign production review/apply/recovery to v1-05, compiler/proposals to v1-04. Full retrieval execution remains downstream; no new milestone number assigned here. v1-06 owns rebuildable lexical/graph index lifecycle under current roadmap. | Original Request — Dependencies / HHKR Ownership; `docs/adr/0006-hierarchical-retrieval-contracts.md` — Ownership; `.ai-factory/ROADMAP.md` v1-04–06; retrofit — Scope | Tasks 4, 7 prove no `ChangeSet` execution or review capability. |
| SQLite adjacency requested, but current OSI policy expressly forbids SQLite/FTS5. Deliver storage-neutral row contract and in-memory derived graph. Actual SQLite tables and FTS5 remain blocked until policy is resolved by owner; no implicit transitive adoption. | Original Request — HHKR scope 5 and Required scope 6; `.ai-factory/RULES.md`; `docs/dependencies.md` — SQLite / FTS5 blocker | Tasks 5, 7, 8 use no SQL runtime/import and preserve `doctor` output. |
| Reviewed explicit/verified record + coherent subject, evidence and claim endpoint bindings is eligible for confirmed traversal. A newly approved material edit to a claim under the same UUID still invalidates the old relation binding. Unreviewed inferred input remains candidate-only, including opt-in stdin proposals. Rejection/history does not appear as a current edge. | Original Request — Required scope 1–4, 8–9; `docs/vault-format.md` — Portable rules; `.ai-factory/RULES.md` | Tasks 1, 3, 4, 6–8 exercise decision, merge and candidate cases. |
| Rename with same UUID/bytes retains evidence; changed bytes or tree version stale the live anchor. Exact archived evidence can remain historical. Missing image/original, duplicate UUID and ambiguous anchor give explicit repair findings. None changes canon. | Original Request — HHKR scope 4, 6 and Additional acceptance; v1-02 handoff — IR, locators, assets | Tasks 2, 4, 8, including real Atlas and rich-vault inputs. |
| Validity and observation filters are independent, optional software/version conditions are exact; supersession keeps the earlier claim. Ordinary relation cycles can be traversed within budget; supersession cycles are invalid. | Original Request — Required scope 3–4; Acceptance criteria | Tasks 4–6 time/cycle checks. |
| Legacy v1 is readable with migration preview only; validated v2 is typed. Independent records survive Git convergence; same-ID markers and digest mismatches are quarantined. Reimport validates wire metadata in memory against exact companion bytes even when destination metadata is absent. | Original Request — Required scope 6 and Acceptance criteria; `docs/vault-format.md` — Portable rules | Tasks 3, 4, 7, 8 use existing `.knowledge` fixtures and clone/companion-only/conflict cases. |
| Whole-command IO and parsing are bounded; both observations and excerpt reads share a pinned root descriptor. Graph traversal distinguishes a target found at an exact cap, exhaustive `no_path`, `budget_exhausted`, and `incomplete_snapshot`. Wikilink resolution requires origin UUID and provenance excerpts are explicit and inert. | Original Request — HHKR scope 3 and 6, security constraints and Acceptance criteria; `src/knot_base/runtime/safe_read.py`, `src/knot_base/domain/links.py` — guarded access/link resolution | Tasks 4–8 root, budget, resolver and demo checks. |

## Architecture and Decisions

- Flow: guarded inventory and reads → unchanged v1-02 IR/tree/links → versioned knowledge decoding → validated snapshot → read-only in-memory adjacency → CLI. Canonical Markdown/portable records and retained originals stay authoritative. Existing graph and retrieval interfaces are preserved.
- Evidence references use UUID identity and hash-bound byte spans, with structural nodes referenced as derived coordinates. Revision or changed content invalidation is explicit. Atomic authoritative writes, stale digest validation immediately before apply, journaling and recovery belong to the review/apply owner.
- One per-record JSON file, explicit immutable lineage, separate time and status axes; no silent migration, winner selection, or semantic verification. Explain reconciliation by recording contradictions, supersession and missing proof rather than changing claims.
- HHKR remains a measurable hypothesis. Downstream stages consume these graph primitives alongside structural, lexical and optional semantic candidates for L0/L1 expansion and budgeted opt-in L2/L3. This plan adds no context composer, reranker or retrieval orchestration.

## Scope

**In scope:** canonical models and schemas, source/claim/evidence/trail lineage, explicit review-status checks, deterministic link/alias resolution, bounded local graph and candidate inspection, lint, lossless interchange validation, legacy previews, fixtures and offline demonstration.

**Out of scope:** canonical writes or migration apply, reimplementing v1-02 ingestion, PDF/DOCX adoption, full-vault automated semantic extraction, durable graph database/index lifecycle, lexical/vector retrieval, GraphRAG clustering, semantic auto-merge, provider benchmarking, network/model/tool integration, production UI or Obsidian plugin.

## Phase Index

1. [Phase 1: Canonical domain and evidence](phase-01-domain.md) — Tasks 1–2
2. [Phase 2: Portable records and vault validation](phase-02-portable-records.md) — Tasks 3–4
3. [Phase 3: Bounded local knowledge graph](phase-03-graph.md) — Tasks 5–6
4. [Phase 4: Read-only CLI, portable fixtures and offline acceptance](phase-04-cli-acceptance.md) — Tasks 7–8

## Cross-Phase Dependencies

- Task 2 depends on Task 1 for shared identity and time values.
- Task 3 depends on Tasks 1 and 2 for the closed wire schema.
- Task 4 depends on Task 3 and verified v1-02 inventory, parser, tree and link contracts.
- Task 5 depends on Task 4 for the confirmed and candidate projections.
- Task 6 depends on Task 5 for revision-bound adjacency and directly consumes Task 4's pinned evidence access and single-link resolver.
- Task 7 depends on Task 6 for query and inspection, directly consumes Task 4 for the pinned session, and uses Task 3's interchange/strict record codec.
- Task 8 depends on Task 7 for CLI, portability and docs acceptance.

## Tasks

### Phase 1: Canonical domain and evidence
- [x] Task 1: Define typed knowledge and temporal status ([details](phase-01-domain.md#task-1-define-typed-knowledge-and-temporal-status))
- [x] Task 2: Define anchored evidence and immutable lineage ([details](phase-01-domain.md#task-2-define-anchored-evidence-and-immutable-lineage)) (depends on 1)

### Phase 2: Portable records and vault validation
- [x] Task 3: Specify strict portable record codecs ([details](phase-02-portable-records.md#task-3-specify-strict-portable-record-codecs)) (depends on 1, 2)
- [x] Task 4: Validate linked knowledge snapshots ([details](phase-02-portable-records.md#task-4-validate-linked-knowledge-snapshots)) (depends on 3)

### Phase 3: Bounded local knowledge graph
- [x] Task 5: Build deterministic graph and entity resolution ([details](phase-03-graph.md#task-5-build-deterministic-graph-and-entity-resolution)) (depends on 4)
- [x] Task 6: Explain paths and inspect inert candidates ([details](phase-03-graph.md#task-6-explain-paths-and-inspect-inert-candidates)) (depends on 4, 5)

### Phase 4: Read-only CLI, portable fixtures and offline acceptance
- [x] Task 7: Expose read-only knowledge commands ([details](phase-04-cli-acceptance.md#task-7-expose-read-only-knowledge-commands)) (depends on 3, 4, 6)
- [x] Task 8: Prove clone portability and document the format ([details](phase-04-cli-acceptance.md#task-8-prove-clone-portability-and-document-the-format)) (depends on 7)

## Commit Plan

- **Commit 1** (after tasks 1–4): `feat(knowledge): validate portable knowledge and anchored provenance`
- **Commit 2** (after tasks 5–8): `feat(knowledge): expose a bounded read-only graph`
- Before each local commit: tests for completed phase, full suite, Ruff lint/format and strict mypy. No AI authorship trailers.

## Risks

- Git merges can be syntactically valid but semantically inconsistent: quarantine by identity and subject digest; retain originals; send any reconciliation through human review.
- Excerpt and approval data can carry private content or false claims: exact guarded snapshot checks, opt-in excerpts, redacted logging and no runtime authority from metadata.
- Structural identity can drift under edits: use separate derived namespaces and fail stale before comparing coordinates. Resource caps bound eager graph construction and adversarial traversals.

## Blocking Open Questions

- Physical SQLite tables remain blocked by the documented license policy. Resolving it is outside this graph plan and is unnecessary for the in-memory acceptance cases. The v1-02 handoff acceptance is recorded; its roadmap checkbox remains an owner milestone decision and does not block this plan.

## Definition of Done

- Preflight and all phase checks pass; no runtime dependency, network call or vault mutation is introduced.
- Canonical identity, evidence, temporal status, and approved relationships survive clone, rebuild and validated export/reimport. Legacy and conflicted records preserve originals and expose repair findings.
- Graph explains confirmed multi-hop results, exhaustive no-path and budget limits; candidates/stale evidence stay distinguishable. Rich notes and the ordered trail remain ordinary Obsidian Markdown.
- Tests, Ruff and strict mypy pass, mandatory documentation is complete, and unrun release gates remain explicitly recorded.

## Implementation Record (2026-12-07)

- Tasks 1–8 completed locally on `main` in two local commits; no branch, worktree, push or PR.
- Local gates: 557 passed, 2 release-only skips; Ruff clean (151 files); strict mypy clean (64 files); `ci/check-v1-02.sh` and `ci/check-v1-03.sh` pass.
- Installed dependency closure: `tools/check_dependencies.py --phase installed --platform linux-x86_64-cpython312` passes after removing an unapproved stray PyYAML and restoring the lock-approved pip 25.0.1 in the local venv. No repository dependency changed.
- Documentation: `docs/knowledge-model.md`, `docs/adr/0008-portable-knowledge-graph.md`, README, vault format, architecture and threat model updated. `docs/v1-02-v1-03-handoff.md` records owner handoff acceptance. `/aif-docs` checkpoint satisfied by these targeted updates; no full docs-navigation retrofit was performed.
- v1-02 roadmap checkbox remains open by design: handoff acceptance is recorded, milestone completion is an owner decision.
- Artifact-wheelhouse and network-isolated CI gates remain `NOT RUN` because no operator-provisioned `KB_WHEELHOUSE` exists; no dependency or network capability was added. SQLite/FTS5 remains `NOT_ADOPTED` by policy.

## Verification Remediation (2026-12-07)

- Fixed the exact-edge-cap path result: an exhausted frontier now returns `no_path` rather than a false `budget_exhausted`; a genuine unconsumed entry still reports budget exhaustion.
- Candidate stdin now refuses proposals with zero evidence IDs and uses strict duplicate-key/non-finite JSON parsing.
- Provenance inspection re-hashes cited attachments, reports `attachments_missing`, uses `MAX_SOURCE_BYTES` for source excerpts, and only returns excerpts for current/historical anchors.
- `graph_digest` now includes temporal fields, anchors, decisions, sources, transformations, events, trails, aliases and classifications.
- `export` verifies each record hash, rejects envelopes over 64 MiB before writing, and performs a final pinned-session validation.
- Non-rejected `supersedes` edges require `observed_at` and a newer source claim; the fixture supersession now carries ordered claim times and regenerated decision digests.
- Ambiguous wikilinks return sorted note candidates; prefix candidates sort by normalized key then UUID; graph query output labels the temporal filter.
- Added structured, redacted `knowledge_*` debug/warn events.
- Added regression tests for path caps, zero-evidence candidates, ambiguous links, attachment status, temporal digesting, supersession direction, fixture manifests, export size, verbose redaction and temporal-filter labeling.
- Local gates: **567 passed, 2 release-only skips**; Ruff clean (151 files); strict mypy clean (64 files); `ci/check-v1-02.sh` and `ci/check-v1-03.sh` pass.
- Artifact-wheelhouse and network-isolated CI gates remain `NOT RUN`; no dependency or network capability was added.

## Offline Demonstration

After implementation: `bash ci/check-v1-03.sh` runs against synthetic fixture bytes, with temporary XDG directories and no services. It checks a two-hop confirmed explanation, a reverse no-path, an explicit evidence excerpt, export/validation parity and legacy lint. Both fixture hashes and all canonical contents remain unchanged.
