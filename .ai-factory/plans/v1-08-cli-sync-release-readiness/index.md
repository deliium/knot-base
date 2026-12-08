<!-- aif:plan-mode:ultra -->
# Ultra Implementation Plan: End-to-end CLI, portable Git state cache and Linux release readiness

Mode: ultra  
Plan ID: `v1-08-cli-sync-release-readiness`  
Branch: `main`  
Created: 2026-12-08  
Readiness: **IMPLEMENTED (local) — Phases 1–5 green; qualified release evidence remains operator-run**

## Original Request
v1-08-cli-sync-release-readiness

# Knot Base v1 / v1-08-cli-sync-release-readiness

Planning task: **End-to-end CLI, portable Git state cache and Linux release readiness**.
Use the exact plan ID `v1-08-cli-sync-release-readiness`.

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
Requires all previous plans 01-07. Treat incomplete safety and losslessness gates as release-blocking, not as TODOs to bypass.

## Goal
Deliver a useful, installable Linux v1 that can read and restructure a real Obsidian vault with approval; search and evaluate knowledge; work with no always-on server on multiple Git-synced devices; and offer a strictly optional second Git-backed immutable computation cache.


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

1. Deliver a reproducible end-to-end CLI scenario: scan an existing Git Obsidian Vault; parse nested Markdown into derived `DocumentTree`; build lexical/optional local embedding + graph indices; run L0 and L1 queries with provenance; compile a rich article into multiple drafts; review and safely apply; reindex only affected material; inspect updated readable notes.
2. Validate **incremental coherence across devices** using two Linux clones and a local bare Git remote: same UUIDv4 canonical notes, divergent paths, changed heading hierarchy, changed image asset, delayed pull, new typed relations, reindex after pull, stale proposal rejection and cache mismatch fallback.
3. Keep live SQLite, FTS/vector index files, lockfiles, model downloads, per-device config and job queues **out** of both Git repositories. Optional private state Git repository contains only immutable content-addressed cached outputs with parser/schema/model/version/asset fingerprints, no private plaintext logs or secrets by default.
4. CLI diagnostics show document-vs-graph boundary, index version, stale structural spans, model capability, source-block coverage, retrieval level chosen and context token ceilings. `kb doctor` helps recover from an absent/rebuilt local index without modifying canonical markdown.
5. Verify offline functions on Linux with no DeepSeek, PageIndex, external embeddings service, LangGraph, remote database or daemon; v1 must still read/index/search and demonstrate draft review through deterministic fixtures.
6. Document strict boundary for v2: ALL end-user interactions through Obsidian and existing/community plugins or a thin Knot Base plugin if needed; no separate web UI or visual editor. Provide stable ACP/MCP/HTTP-compatible contracts only as justified, not extra services in v1.
7. Include a release matrix for HHKR (L0/L1 implemented & tested; L2/L3 optional/capability-gated), link/provenance and source preservation, ChangeSet safety, licensing, Linux packaging and cross-device integrity; blockers stay `FAIL`/`UNKNOWN` instead of a false release-ready claim.

## Additional acceptance checks

- Rebuilding all local derived indexes after deleting them yields the same canonical knowledge and consistent query evidence on identical sources; git operations never push or branch automatically.
- Under a changed source hierarchy, no stale `StructuralNode` is treated as canonically approved knowledge or reused without index validation.

## Required scope
1. Consolidate CLI UX: `kb init|doctor|vault scan|vault migrate-ids --dry-run|source ingest|index build|index refresh|search|graph path|compile|proposals list|proposals show|proposals diff|proposals approve|proposals apply|review|lint|eval run|eval report|cache status|sync verify`. Use consistent `--vault`, `--json`, `--dry-run`, `--offline`, `--no-llm`, `--max-cost` options where meaningful. Confirm exact names against existing code; document stable subset and experimental commands.
2. Complete end-to-end workflow: index existing vault; pick rich article; create an open, evidence-preserving refactoring proposal; show a human-readable proposed hierarchy, tables/images/links, approve and apply safely; ask/search resulting wiki; rerun input idempotently with no duplicate notes.
3. Fully local installation on Arch-derived Linux and mainstream Linux, with pip/uv or conventional FOSS packaging choices; local open models optional; nothing depends on a desktop GUI, cloud LLM, proprietary binary or always-running service. Include Linux installation and offline demo.
4. Define and (at small scale) implement an **optional** `CacheStore` Git backend: immutable content-addressed objects (`source_hash + asset_hashes + model/prompt/parser/schema_version + settings`), versioned manifests, no mutable global index blobs and no secrets. Refuse cache when provenance differs; vault remains authoritative. Keep cache opt-in and private by default; add a dry-run cache garbage-collection report.
5. Simulate two independent Linux devices/clones syncing the canonical vault through a local bare Git remote and optional state repo. Check UUID continuity, stale cache invalidation, conflict avoidance, offline divergence, delayed pull, and no unintended push or automatic Git branch creation. Document single-writer recommendation and concurrent-approval limitations.
6. Validate recovery after interrupted import/compile/apply; audit integrity, ID collisions, table/asset preservation, graph index rebuild, staleness checks and Python package reproducibility. `kb doctor` reports actionable errors without leaking secrets.
7. Include Linux CI: tests, type/lint, OSS license checks, security hygiene, distributable package checks, CLI demos and reproducible e2e scenarios. Pin/lock dependencies responsibly and publish an SPDX/SBOM report where supported by FOSS tooling.
8. Provide API/adapter boundary documentation for future Obsidian UI via ACP/MCP/HTTP and existing plugins (Agent Client/Sediment concepts), but do **not** implement v2 Obsidian UI, custom editor or mandatory persistent server.
9. Produce user documentation: architecture, vault structure, source vs synthesized notes, UUID policy, approvals, safety, two-repo sync tradeoffs, local embeddings, LLM privacy, exact CLI walkthrough and known limitations. No hardcoded machine-specific paths.
10. Prepare an honest release checklist with explicit PASS/FAIL/UNKNOWN evidence from actual tests, known bugs, threat model, risk register, and backward compatibility with the original vault and pure Obsidian.

## Out of scope
Hosted collaboration, remote backend/daemon, GUI/editor, mobile plugin, forced Git LFS/large binary cache, SaaS observability, proprietary model dependencies, automatic push/rebase/branching.

## Acceptance criteria
- A clean Linux setup can install and exercise the documented E2E demo using only open-source libs; optional LLM or embedding calls disabled without broken core functionality.
- At least two independent local clones can consume a shared Git-synced vault and optional immutable cache without sharing live SQLite or silently rewriting one another's Markdown.
- A rich article's original assets and values remain recoverable; UUIDv4, backlinks, source references, approval audits and note readability work without a running backend.
- All code and transitive dependency licenses inventoried; no closed/unverifiable dependency in release path.
- Release is blocked if tests cannot prove safety gates; never label unrun benchmarks or unavailable integrations as verified.

## Settings
- Testing: yes
- Logging: verbose, structured and redacted
- Docs: yes (mandatory `/aif-docs` checkpoint)
- Methodology: TDD for safety-critical changes; deterministic behavior and explicit tests throughout.
- Git: enabled, `main` only; `git.create_branches: false`, `workflow.plan_id_format: slug`; incremental local commits, no AI authorship trailers.

## Roadmap Linkage
Milestone: "v1-08 — Local Git convergence and v1 qualification"  
Rationale: This bundle qualifies the installed offline CLI, user-operated Git convergence, portable cache and release gates without expanding the v2 product surface.

## Preflight and Dependency Gates

All seven predecessor checklists are complete in the repository. Ownership and evidence are distinct from release readiness.

| Predecessor | Consume, do not reimplement | Required evidence |
|---|---|---|
| [v1-01](../v1-01-project-foundation-architecture/index.md) | Typed UUID/span/tree/index/context contracts, ports, Linux guard and capability bundles | [Retrofit](../../../docs/v1-01-existing-plan-and-implementation-retrofit.md) found; real `domain/{identity,structure,indexes,retrieval,context}.py`, `ports.py`, `bootstrap.py` and architecture tests confirm its relevant claims. Rerun on approved baseline. |
| [v1-02](../v1-02-vault-source-ingestion/index.md) | Guarded inventory, lossless Markdown IR, manifests, stable IDs and inert imports | `ci/check-v1-02.sh`, rich fixture preservation and interrupted import checks; PDF/DOCX remain unavailable. |
| [v1-03](../v1-03-knowledge-model-provenance/index.md) | Typed confirmed graph, claims/links/anchors and portable `.knowledge/` | `ci/check-v1-03.sh` and graph/portable evidence integrity. |
| [v1-04](../v1-04-hybrid-knowledge-retrieval/index.md) | Native FTS5, lexical/graph fusion, L0/L1 grounding and context; optional dense seam | `ci/check-v1-04.sh`, schema/stale checks and capable FTS5; real unqualified models stay `NOT TESTED`. |
| [v1-05](../v1-05-knowledge-compilation-refactoring/index.md) | Frozen inputs/checkpoints, reviewed-ready draft artifacts, byte-preserving render and lineage | `ci/check-v1-05.sh` and [compiler-to-review handoff](../../../docs/v1-05-v1-06-handoff.md); exact rich-block/asset recoverability. |
| [v1-06](../v1-06-changeset-approval-safety/index.md) | Existing `ReviewedChangeSet` and sole applier, journal and recovery | `ci/check-v1-06.sh` and existing refusal/crash tests; require independent live drift and MOVE/ARCHIVE recovery proof before release. |
| [v1-07](../v1-07-evaluation-quality-benchmarks/index.md) | Sealed native/offline evaluation corpus, versioned receipts, installed smoke and `eval-evidence.json` when present on the reviewed revision | `ci/check-v1-07.sh` and installed evidence bound to actual build provenance; confirm staged improvements landed before relying on them. No unrun candidate claims. |

**Observed during planning:** `main` at `b8fca7c0bb21407f829352489460de8bc4ba1ebf`. An isolated source archive of that revision built and installed a wheel with the local CPython 3.12 tooling, then passed **831 tests, 2 skipped** (installed-wheel qualification/profile assertions) and **all six demos, v1-02 through v1-07**. This is a local pinned diagnostic, without a reviewed wheelhouse or network namespace. The editable worktree at its earlier observed state had in-progress v1-07 changes and returned **22 failed, 809 passed, 2 skipped**; scorer constructors did not match changed evaluation report contracts. The worktree continued changing during inspection. Do not conflate those snapshots or assume the earlier failures describe its final state.

**Blocking implementation preflight:** Select a reviewed clean `main` revision; rerun predecessor gates and resolve any v1-07 in-progress work/regressions through its owner first. Reconcile the request's OSI-only runtime wording with ADR 0009's narrow official public-domain SQLite/FTS5 exception before clearance; no implicit additional exception or alternative backend. If any required predecessor contract fails, keep this bundle design-only and record owning milestone/gate.

**Blocking release evidence:** Operator-reviewed artifacts and installed namespace runs on both target families, first-party `CC0-1.0` disposition, exact runtime license inventory, end-to-end v1-08 preservation, approval/recovery and cross-device tests remain required. Qualified evidence is currently `UNKNOWN`; any reproduced required failure remains `FAIL` until corrected and reverified.

| Planning-time evidence | Status | Limit |
|---|---|---|
| Committed predecessor tests, local build/install and v1-02–07 demos | `PASS` | Pinned `b8fca7c`; two qualification-only skips. |
| Earlier in-progress v1-07 checkout test run | `FAIL` | 22 evaluation failures on the observed dirty snapshot; rebaseline required. |
| Required v1-08 HHKR/apply/losslessness and two-clone acceptance | `UNKNOWN` | Planned tests have not been implemented or run. |
| Qualified Arch-derived and mainstream installs, reproducibility, licensing and SPDX | `UNKNOWN` | No reviewed wheelhouse, namespace host runs or final license disposition in this session. |
| Optional real dense/LLM, L2/L3 and candidate comparisons | `UNKNOWN` | `NOT TESTED`; no qualification claim. |

## Requirements Reconciliation

Authority: Original Request and project rules govern scope, roadmap/current ownership governs milestone numbering, tested code governs feature availability. The retrofit's former v1-04/v1-05 compiler/apply numbering and SQLite `NOT_ADOPTED` status are historical. ADR 0009 describes the existing runtime; the narrower license wording in this request is the policy gate above.

| Decision / supported combination | Source path and section | Verification evidence |
|---|---|---|
| Existing Git vault + isolated XDG; init selected / dry-run / different selection | Original Request Required 1/3, `.ai-factory/RULES.md` | Correct existing root required; only execute persists local config; reject overlap and changes to existing different selections. Task 4. |
| Valid UUID, missing/legacy/duplicate, malformed, or stale identity draft | Original Request UUID, `docs/vault-format.md` | Scan read-only, propose only valid inert drafts, stale/ambiguous refuse; reviewed write preserves other bytes. Task 5. |
| Offline L0/L1; dense absent or qualified; L2/L3 optional; explicit network request vs zero spend | Original Request HHKR 4/5 and Required 1, ADR 0006/0009 | Grounded results or explicit abstention/unavailable; no provider invocation under offline flags; separate optional capability evidence. Tasks 4, 8–9. |
| Repeat immutable stage; no-change on fresh checkout with approved provenance and verified outputs; changed input/destination; stale/foreign review; crash/replay | Original Request Required 2/5/6, `docs/compiler.md`, `docs/approval-and-recovery.md` | Compare Atlas bytes, assets, stable UUIDs and origin-specific live intake/apply bindings; verify retry with empty XDG and exact journal restoration in failure cases. Tasks 5–6. |
| Same HEAD changed projection vs changed HEAD equal projection; missing/matching/stale index; failure before vs after replacement | Original Request HHKR 2/4, `docs/retrieval.md` | Current scope/bytes independently checked; pre-publication failures preserve the old generation, durability uncertainty stays explicit, and fresh build returns equivalent evidence. Tasks 7–9. |
| Disabled cache; valid provenance hit; mismatch/corruption; unsupported no-replace; dry-run GC | Original Request Required 4 and HHKR 3 | Immutable typed payload only, concurrent publication never overwrites, fallback on bad input, no deletion or authority; object-only repo. Task 10. |
| Equal/ahead/behind/diverged/unknown plus dirty/recovery state; stale tracking observations | Original Request Required 5; `.ai-factory/RULES.md` | Read-only probes and direct Git byte/metadata assertions; operator fast-forward/divergence exercised with cached and uncached modes. Tasks 11–12. |
| Local tests vs qualified installed evidence; required failed/missing vs optional unavailable | Original Request Required 7/10; `docs/dependencies.md` | Reuse installed eval producer; matrix binds source, wheel and evidence to distinct host runs, with required failure/unknown blocking release. Tasks 13–15. |

## Architecture and Decisions

- Use `cli.py` as the argparse edge and `bootstrap.py` as sole composition root. Review/apply retain scope-bound and revision-bound human approval via `ChangeApplier`; all imported/model content remains inert. No path traversal, symlink escape, private logging or ambient network use.
- Distinguish canonical UUID, ephemeral tree/node/span, graph relation ID, observed knowledge revision/retrieval generation, and checkout-local Git HEAD/fingerprint/device/inode. Git shares canonical approved Markdown, attachments and `.knowledge/`; only versioned allowlisted artifacts may cross the optional cache Git boundary; local runtime stays XDG.
- Linux v1 uses stdlib and existing reviewed tooling. Ship vectorless lexical/graph and budgeted structural context; keep local embeddings optional and L2/L3 unclaimed until admitted/tested. Explicit index refresh does per-note posting work after independently checking live bytes; scans and verification remain bounded but may cover the entire vault.
- The first portable computation artifact is deterministic protected-block statistics, not portable structural nodes or mutable indices. Sync verify only observes; users control Git. Validation and coverage assertions never substitute cache results for canonical evidence.

## In Scope
- Existing-vault CLI onboarding and compatibility; guarded ID migration review flow; deterministic rich compilation/approval/recovery and retrieval; optional private Git cache/status/dry-run GC; local two-device verification; installed Linux qualification and docs.

## Out of Scope
- Hosted collaboration, automatic Git mutation, remote backend/daemon, live-runtime Git sync, proprietary services or new dependency adoption, mobile/Obsidian UI or editor, Git LFS, bulk redesign of v1-01–07, automatic deletion/history rewrite, and unqualified model/parser/candidate rollouts.

## Risks
- **Critical — data loss or stale approval:** regressions first, independent live preconditions, exact retained source/asset tests and disposable crash recovery; failure blocks release.
- **High — divergent approvals or cache poisoning:** approvals and state remain checkout-local, single-writer runbook, matching cache metadata only for advisory results.
- **High — unsupported license or packaging claim:** hold release for reviewed exact-artifact evidence and two actual distro runs; optional and unrun items remain explicit.
- **Medium — incremental resource cost:** bounded scan/context/temp disk, measure actual posting reuse, no distributed design or promises of sublinear scans.

## Phase Index

1. [Phase 1: Predecessor gates](phase-01-predecessor-gates.md) — Tasks 1–3
2. [Phase 2: CLI and approval](phase-02-cli-and-approval.md) — Tasks 4–6
3. [Phase 3: Incremental HHKR](phase-03-incremental-hhkr.md) — Tasks 7–9
4. [Phase 4: Portable cache and sync](phase-04-portable-cache-and-sync.md) — Tasks 10–12
5. [Phase 5: Linux release qualification](phase-05-linux-release.md) — Tasks 13–15

## Cross-Phase Dependencies

- Task 2 depends on 1; Task 3 depends on 1 and 2. Task 4 depends on 1–3 and the recorded policy clearance. Tasks 5 and 6 depend on 4 and 5 respectively.
- Task 7 depends on 6. Task 8 depends on 7. Task 9 depends on 6–8.
- Task 10 depends on 9. Task 11 depends on 5, 9 and 10 (read-only cache status). Task 12 depends on 6 and 9–11.
- Task 13 depends on 3 and 12. Task 14 depends on 12 and 13. Task 15 depends on 5–6, 9, and 12–14.

## Tasks

### Phase 1: Predecessor gates
- [x] Task 1: Reconcile and pin the baseline ([details](phase-01-predecessor-gates.md#task-1-reconcile-and-pin-the-baseline))
- [x] Task 2: Verify numbered predecessor handoffs ([details](phase-01-predecessor-gates.md#task-2-verify-numbered-predecessor-handoffs)) (depends on 1)
- [x] Task 3: Qualify the policy inputs ([details](phase-01-predecessor-gates.md#task-3-qualify-the-policy-inputs)) (depends on 1, 2)

### Phase 2: CLI and approval
- [x] Task 4: Consolidate the command surface ([details](phase-02-cli-and-approval.md#task-4-consolidate-the-command-surface)) (depends on 1, 2, 3)
- [x] Task 5: Qualify live approval and migration bindings ([details](phase-02-cli-and-approval.md#task-5-qualify-live-approval-and-migration-bindings)) (depends on 4)
- [x] Task 6: Prove the rich article workflow and repeat behavior ([details](phase-02-cli-and-approval.md#task-6-prove-the-rich-article-workflow-and-repeat-behavior)) (depends on 5)

### Phase 3: Incremental HHKR
- [x] Task 7: Make incremental publication deterministic and atomic ([details](phase-03-incremental-hhkr.md#task-7-make-incremental-publication-deterministic-and-atomic)) (depends on 6)
- [x] Task 8: Expose index health and bounded diagnostics ([details](phase-03-incremental-hhkr.md#task-8-expose-index-health-and-bounded-diagnostics)) (depends on 7)
- [x] Task 9: Wire refresh into the offline workflow ([details](phase-03-incremental-hhkr.md#task-9-wire-refresh-into-the-offline-workflow)) (depends on 6, 7, 8)

### Phase 4: Portable cache and sync
- [x] Task 10: Implement immutable opt-in cache ([details](phase-04-portable-cache-and-sync.md#task-10-implement-immutable-opt-in-cache)) (depends on 9)
- [x] Task 11: Verify Git convergence without mutation ([details](phase-04-portable-cache-and-sync.md#task-11-verify-git-convergence-without-mutation)) (depends on 5, 9, 10)
- [x] Task 12: Exercise two independent Linux clones ([details](phase-04-portable-cache-and-sync.md#task-12-exercise-two-independent-linux-clones)) (depends on 6, 9, 10, 11)

### Phase 5: Linux release qualification
- [x] Task 13: Run the installed artifact and reproducibility gates ([details](phase-05-linux-release.md#task-13-run-the-installed-artifact-and-reproducibility-gates)) (depends on 3, 12)
- [x] Task 14: Publish user workflows and future UI boundary ([details](phase-05-linux-release.md#task-14-publish-user-workflows-and-future-ui-boundary)) (depends on 12, 13)
- [x] Task 15: Enforce the release evidence matrix ([details](phase-05-linux-release.md#task-15-enforce-the-release-evidence-matrix)) (depends on 5, 6, 9, 12, 13, 14)

## Commit Plan

- **Commit 1** (after Tasks 1–3, only if recording tracked preflight evidence): `docs: record v1 release preflight decisions`
- **Commit 2** (after Tasks 4–6): `feat(cli): complete reviewed offline authoring workflow`
- **Commit 3** (after Tasks 7–9): `fix(retrieval): qualify deterministic local index refresh`
- **Commit 4** (after Tasks 10–12): `feat(sync): verify local convergence and portable cache`
- **Commit 5** (after Tasks 13–15): `build: qualify offline Linux distribution and evidence`
- Run tests, Ruff lint/format and strict mypy before each actual commit, on existing `main`, locally.

## Offline Demonstration

After clearance and implementation, `bash ci/check-v1-08.sh` checks the installed and development CLI routes in disposable Linux fixtures and local bare repos. The short human walkthrough binds `VAULT` to an absolute clone of the Atlas fixture, `ATLAS` to its fixture UUID, `BUNDLE` to the admitted evaluation fixture, and the example IDs/digests to outputs from the preceding commands:

```bash
kb init --vault "$VAULT" --dry-run
kb doctor --vault "$VAULT" --json
kb vault scan --vault "$VAULT" --json
kb vault parse --vault "$VAULT" --path atlas.md --require-tree --json
kb index build --vault "$VAULT" --json
kb search Atlas --level l0 --vault "$VAULT" --json
kb search Atlas --level l1 --graph --context-tokens 1024 --vault "$VAULT" --json
kb compile stage --note "$ATLAS" --offline --no-llm --max-cost 0 --vault "$VAULT" --json
kb proposals stage --origin compiler --proposal "$DRAFT" --version "$DRAFT_VERSION" --vault "$VAULT" --json
kb review --proposal "$REVIEW" --version "$VERSION" --section coverage --vault "$VAULT"
kb proposals diff --proposal "$REVIEW" --version "$VERSION" --vault "$VAULT"
kb proposals approve --proposal "$REVIEW" --version "$VERSION" --digest "$DIGEST" --vault "$VAULT"
kb proposals apply --proposal "$REVIEW" --version "$VERSION" --digest "$DIGEST" --vault "$VAULT"
kb index refresh --vault "$VAULT" --json
kb search Atlas --level l1 --vault "$VAULT" --json
kb sync verify --vault "$VAULT" --json
kb cache status --vault "$VAULT" --json
kb eval run --bundle "$BUNDLE" --subset smoke --suite baseline --json
kb eval report "$RUN_ID" --format json
```

Approve/apply interactively, after inspecting the exact diff. Immediately after apply, `sync verify` reports the intended uncommitted worktree changes; the operator commits and synchronizes explicitly before expecting a clean aligned result. The harness additionally verifies typed graph queries, retained protected content, repeat behavior, normalization of evidence across fresh XDG, and operator-driven clone/cache hit and fallback scenarios.

## Definition of Done

- Reviewed clean predecessor baseline, policy decision and qualification gates cleared; predecessor responsibilities preserved.
- Tested CLI completes offline authoring, safe approvals/recovery, incremental L0/L1 evidence and evaluation; stable subset and limits documented. No silent ID/Markdown changes, duplicate reruns or stale evidence use.
- Two clones converge with operator Git, independently rebuilt XDG and optional verified immutable computation objects. Git, cache and approval authority stay separate.
- Required release matrix rows pass with actual Linux distro, installed build/receipt, security/losslessness, license/SBOM and reproducibility evidence. Unknown/failing rows keep release blocked. Optional integrations and human semantic judgments are not overclaimed.
