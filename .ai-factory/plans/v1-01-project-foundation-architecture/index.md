<!-- aif:plan-mode:ultra -->
# Ultra Implementation Plan: v1-01-project-foundation-architecture

Mode: ultra
Branch: main
Created: 2026-12-04
Baseline: `d2137a6` (`Initial commit`)
Status: planning complete; Tasks 1–12 implemented and verified; HHKR retrofit Tasks 13–18 amended and implemented

## Original Request

v1-01-project-foundation-architecture

# Knot Base v1 / v1-01-project-foundation-architecture

Planning task: **Project foundation, architecture and Linux/FOSS guardrails**.
Use the exact plan ID `v1-01-project-foundation-architecture`.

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

## Retrofit Amendment (2026-12-07)

Tasks 1–12 remain complete and verified. A follow-up audit against the HHKR
requirements found missing foundation contracts for note-versus-structure identity,
document hierarchy, derived index invalidation, grounded retrieval, context budgets,
adaptive L0–L3 policy and provider metadata. Tasks 13–18 add only those contracts,
tests, and documentation. They do **not** implement Markdown parsing/tree building
(v1-02), graph extraction (v1-03), HHKR retrieval/context execution (v1-04), the
compiler (v1-05), the production writer (v1-06), evaluation (v1-07) or sync/release
(v1-08). No canonical vault bytes are written.

## Goal
Establish a minimal, executable and testable architecture for Knot Base from a new/unknown repository. Provide stable interfaces and repository conventions so all seven later plans can be implemented without incompatible assumptions. This is an infrastructure plan, not a placeholder document-only phase.

## Required scope
1. Inspect repository state and generate project vision/requirements, architecture decision records (ADRs), threat model and module dependency boundaries. Describe a specific end-to-end flow: source -> parse -> analyze -> proposals -> approval -> canonical Markdown -> rebuildable index.
2. Bootstrap an installable Python `src/knot_base` distribution providing `kb --help`, `kb doctor`, `kb version`; configure `pyproject.toml`, version policy, Python 3.12+, `pytest`, `ruff`, `mypy` (or equivalent FOSS type checker), `coverage`, logging, isolated development environment; reproducible Linux commands and CI using only FOSS toolchain.
3. Specify typed interfaces / Protocols and simple dependency injection for `VaultRepository`, `DocumentParser`, `SourceStore`, `KnowledgeRepository`, `GraphRepository`, `RetrievalProvider`, `EmbeddingProvider`, `LLMProvider`, `KnowledgeCompiler`, `ProposalStore`, `ApprovalGateway`, `ChangeApplier`, `CacheStore`, `JobRunner` and `AuditStore`. Avoid implementing the mature business logic from subsequent plans.
4. Define XDG runtime discovery and safe, per-vault ID mapping: canonical note UUIDv4 versus local vault fingerprint, without committing secrets or device paths. Propose config validation, default-deny remote access, no global mutable singleton.
5. Describe canonical Markdown/YAML and portable `.knowledge/` metadata boundaries (approved policy/decisions/relations) versus XDG local cache/SQLite. Optional private state Git repo is a future provider behind an interface, not a hard dependency.
6. Establish API-safe error taxonomy, structured results, typed change proposals, issue severities, operation and content hashes, revision/staleness rules, structured redacted logs and deterministic random/time injection for tests.
7. Define a license policy and reusable gate: inventory all runtime/dev/transitive dependencies with SPDX IDs; block non-OSI or unknown licenses until manually validated. Check license compatibility for any candidate's code; document different obligations for permissive and copyleft dependencies. Add automated SBOM/licensing checks where supported by FOSS tools.
8. Define minimal Linux threat model (untrusted Markdown, HTML/PDF and LLM outputs, symlink escape, path traversal, malicious prompts, Git state divergence, overwritten attachments, exposed secrets). Include specific testable mitigations.
9. Document user-facing v1/v2 boundaries, expected CLI commands and strict 'main only' workflow; no web app/editor/Obsidian plugin in v1.
10. Define project fixtures: miniature valid Obsidian vault with tables, images, diagrams, Markdown edge cases, broken links, and a bare Git remote emulation for later multi-device tests.

## Out of scope
No actual document conversion, knowledge extraction, embeddings, GraphRAG pipelines, direct vault writes, browser UI, proprietary dependencies, or distributed server.

## Acceptance criteria
- `kb --help` and `kb doctor` work in a clean Linux virtual environment without internet once dependencies are installed.
- Unit tests and static checks pass; CI does not need paid API keys; package can be built/installed using an open toolchain.
- ADRs unambiguously specify note UUIDv4, read-only until approval, who writes canonical content, local-vs-Git data ownership, interfaces, allowed licenses, user data security and the eight-plan dependency graph.
- An architecture contract test confirms downstream adapters cannot bypass `ApprovalGateway` / `ChangeApplier` for persistent knowledge writes.
- A dependency inventory with validated SPDX/compatibility exists; no proprietary or unresolved license silently accepted.

## Settings

- Plan ID and canonical description slug: `v1-01-project-foundation-architecture`.
- Testing: yes (unit, negative/property-based, integration, architecture, installed-wheel).
- Logging: verbose (development DEBUG, redacted structured stderr; no secrets, prompts or source bytes).
- Docs: yes (mandatory `/aif-docs` checkpoint).
- Methodology: TDD for path safety, redaction, approval and write-boundary code; explicit deterministic tests for other work.
- Git: enabled; incremental local commits on existing `main`. No branches, worktrees, PRs or automatic push. No Git writes in planning.
- Roadmap and research: configured project artifacts are absent; no existing milestone or research source linked.

## Repository Evidence and Preflight

- The only tracked paths at the baseline are `.gitignore` (Python-oriented) and `LICENSE` (`CC0-1.0`). Local agent, editor and AI Factory setup are untracked. There is no product source, package metadata, CI, tests, real vault, project architecture/rules or prior plan. All implementation paths in phases are proposed, except where an earlier task explicitly supplies them.
- **Earlier v1 dependencies: none.** This is slot 01. Consequently no missing predecessor blocks it. Before code changes, reconfirm `git symbolic-ref --short HEAD` yields `main`, preserve unrelated working-tree files, and recheck if a roadmap or product code has appeared.
- **Foundation admission gate:** no tool or dependency is qualified by this plan. Task 2 verifies the interpreter, bootstrap artifacts and selected wheels against reviewed provenance, maintenance, SPDX/OSI, obligations and hashes before installation; it verifies installed dependency and native-link closure before build. A failing tool or platform profile is blocked until there is a fully qualified equivalent or a user decision. If the distro packages require SQLite even for a minimal interpreter, qualify a CPython 3.12 build with `_sqlite3` disabled and no required SQLite package/linked library.
- **Downstream design-only blocker (06/08):** [upstream SQLite is public domain](https://sqlite.org/copyright.html); public domain is not an [OSI-approved license](https://opensource.org/faq/#public-domain). Therefore the requested SQLite FTS5 runtime and the OSI-only policy cannot both be satisfied by upstream SQLite under the stated terms. Block the SQLite-dependent design from implementation/release until the owner records a narrowly scoped public-domain policy change, identifies an actually qualified FTS5-compatible distribution, or changes the index requirement to a qualified alternative. Keep retrieval contracts storage-independent. Foundation `doctor` reports this capability skipped and does not load SQLite. Use independently qualified coverage tooling that does not pull in SQLite.
- **Product release gate:** the existing first-party `CC0-1.0` is [not OSI-approved](https://opensource.org/faq/#cc-zero). Preserve it; record the actual dedication when building a private test wheel. Before publishing a product claimed to be OSI-licensed, the owner must settle and document the first-party license. This is distinct from third-party dependency admission. No release is part of this plan.

## Requirements Reconciliation

Authority: the Original Request governs product behavior; `.ai-factory/config.yaml` governs the matching planning/Git workflow. `LICENSE` is evidence of the repository's current license, not an exception for dependencies. There is no existing roadmap or code contract to override the request. The following rows refer to subsections of the verbatim request above.

| Decision / supported combination | Source and interpretation | Planned verification |
|---|---|---|
| Valid or absent local config, no vault selected → successful read-only doctor; valid explicit root overrides selection after schema validation; malformed config, unsafe/missing selection or unsupported platform get distinct typed outcomes without side effects | Required scope 2/4/8; XDG defaults and typed diagnostic refine “Linux-first” | Tasks 4–6 pinned error projection, guarded reads and isolated CLI tests; Task 11 installed CLI |
| Same note across rename/checkout → same UUIDv4, separate local per-root fingerprints; missing/noncanonical/duplicate `id` → block ambiguous identity, draft reviewed migration | UUIDv4 principle and scope 4/5; fixture filenames are not identity | Tasks 5/7/10 property, legacy and clone tests; 02/05 migration gates |
| Analysis/indexing → read/stage or rebuild locally; draft, refusal, missing or forged approval → no persistent knowledge write; valid approval on exact revision → sole applier | Approval and provenance principles; scope 1/3/6 | Tasks 8–9 call order, fake permit/denial and direct adapter access checks; 05 real apply tests |
| Changed checkout instance, base, UUID, bytes, destinations or policy → invalidate approval; a replay cannot mutate twice; interruption → recover only known states, retaining original/preimage; canonical vault wins over stale index | Scope 5/6/8 and approval rules; concurrency limits are explicit | Tasks 8–9 split capabilities, substitute-root and replay tests; 05 journal and race tests; 06/08 rebuild/divergence gates |
| Git carries Markdown, attachments, approved portable decisions and evidence; local temporary state is never committed; optional private Git results are immutable and future-only | Scope 5/10, canonical-vault constraint | Task 10 compares actual clone bytes with the full checked-in specimen manifest; 08 no runtime files in synthetic history |
| Default offline / invalid config → no remote I/O; opt-in in config alone creates no request and grants no model tool; future network needs specific user consent | Linux, FOSS and sovereignty principles; scope 4/8 | Tasks 6, 9, 11 network namespace and fakes; 07 hostile-output tests |
| Reviewed artifacts only → may install; verified installed dependency/native closure → may build; unknown, incompatible or non-OSI → block; SQLite remains pending | Scope 7 and FOSS policy constrain the SQLite implementation detail; `LICENSE` needs separate project-release treatment | Task 2 pre-install rejection, real lock and installed SPDX closure; Task 11 verifies the wheel origin in CI |
| Existing Git `main`, `git.create_branches: false`, `workflow.plan_id_format: slug`; v1 CLI, v2 Obsidian control surface | Scope 9 and `.ai-factory/config.yaml` (`git`, `workflow`); consistent | Tasks 1/12 inspect the actual config and Git ref; installed entry point only |

## Architecture and Decisions

- End-to-end: an explicitly selected source is staged locally with exact byte digest → parser produces inert structured blocks and attachment/source locators → analyzer identifies evidence and changes → compiler drafts a typed ChangeSet covering preservation → user reviews preview and approves exact digest/revision → verified permit reaches the sole ChangeApplier → approved Markdown, originals and portable metadata become authoritative → rebuildable lexical+graph runtime refreshes from vault. A note split must preserve old evidence, table cells, figures, code, formulas and citation contexts; the reviewer handles semantic judgments that hashing cannot.
- Plain Python domain values and Protocols define the inward boundary; only composition wires Linux runtime or providers. The baseline ships no optional provider, network client or canonical writer. Use versioned results, DTOs and error codes so future Obsidian, ACP or MCP callers need no filesystem privileges.
- Use canonical note UUIDv4 and separate source/chunk namespaces. The XDG fingerprint only scopes local state to a checkout path; it is never synchronized and never used as content identity or sufficient approval.
- Allow analysis and local derivation without approval. Knowledge and durable archival writes require digest-bound human authorization; app policies are separate from untrusted source instructions.

## Numbered v1 Dependency Graph

Only 01 is an actual plan ID in this repository. The numbers, ownership and edges for 02–08 below are a **proposed coordination contract**, not discovered plan filenames or completion claims. Each later plan must verify its actual predecessor bundles and runnable gates before implementation; if missing/incomplete, mark preflight blocked and do design only. Plans should consume predecessor seams or explicitly review a contract change, rather than copy them.

| Slot | Depends on | Owns and must verify before downstream use |
|---|---|---|
| **01 — `v1-01-project-foundation-architecture`** | None | Qualified offline package/CLI, typed ports, guarded read, approval contract proof, fixture and ADRs. Verify Tasks 1–12. |
| **02 — `v1-02-vault-source-ingestion` (Vault identity and Obsidian format)** | 01 | Read-only vault inventory, lossless Markdown/metadata and ID diagnostics/migration drafts; test malformed/duplicate IDs, Unicode and unchanged rich bytes; no apply. |
| **03 — Sources and parsing** | 01, 02 | Local stage, bounded inert parsers, assets, provenance and source/locator contracts; verify unsafe/oversized inputs can't execute, fetch or overwrite; only proposes archive operations. |
| **04 — Compiler and proposals** | 02, 03 (01 transitively) | Offline analysis, preservation/evidence mapping and typed restructure/link drafts; verify no mutation and reviewable changes over rich specimens. |
| **05 — Review, apply and recovery** | 02, 03, 04 (01 transitively) | Trusted human confirmation and sole production writer for all canonical operations; verify stale/collision/escape cases, recovery fault tests, original retention and exact authorization. Local journal may use approved filesystem primitives without SQLite. |
| **06 — Rebuildable lexical and graph index** | 02, 04, 05 (01/03 transitively); SQLite policy blocker above | Vectorless search and graph, revision-tagged incremental/rebuild parity, local index lifecycle; verify indexing never writes canon; SQLite/FTS5 adoption blocked pending policy resolution. |
| **07 — Optional provider integrations** | 03, 04, 06 (01/02/05 transitively) | Qualify optional embeddings and LLM adapters only where offline baseline is intact; verify request-level consent, inert output, no tools and refusal on unavailable provider. Optional providers never become required. |
| **08 — Local Git convergence and v1 qualification** | 05, 06, 07; all earlier slots verified transitively | Multi-device local-remote simulation, Git divergence and cache invalidation, offline end-to-end approval/rebuild, package/CLI docs acceptance and tested absence of optional providers. SQLite and applicable project release gates must be resolved for v1 release. |

## Scope

- **In scope:** executable Linux foundation; CI and FOSS qualification; requirements, architectural decisions and reviewable threat model; typed ports, deterministic values and fail-closed composition; XDG config, guarded reads and fixture-driven local Git emulation; HHKR foundation contracts (note/structure identity, document tree, derived indexes, grounded retrieval, context budgets, adaptive levels, provider metadata).
- **Out of scope:** source conversion/extraction, actual canonical mutations or migration, SQLite/FTS5 adapter, embeddings, GraphRAG, plugin or other UI, hosted service or distributed runtime, proprietary components, production Git sync or optional private Git backend.

## Phase Index

1. [Phase 1: Decisions and toolchain](phase-01-decisions-and-toolchain.md) — Tasks 1–3
2. [Phase 2: Linux runtime discovery and diagnostics](phase-02-linux-runtime.md) — Tasks 4–6
3. [Phase 3: Provider and approval contracts](phase-03-provider-and-approval-contracts.md) — Tasks 7–9
4. [Phase 4: Portable specimens and offline verification](phase-04-fixtures-and-offline-ci.md) — Tasks 10–12
5. [Phase 5: HHKR foundation contracts](phase-05-hhkr-foundation-contracts.md) — Tasks 13–18

## Cross-Phase Dependencies

- Task 2 depends on Task 1's license policy; Task 3 uses Task 2's qualified toolchain.
- Task 4 depends on Task 3's package layout. Task 5 uses Task 4's result types; Task 6 depends on Tasks 3–5 for entry point, diagnostics and safe discovery.
- Task 7 follows Task 6's runtime checkpoint and uses Tasks 4–5 for shared types; it introduces the independent ports, identity tests and initial type-checking fakes. Task 8 consumes these to define the approval and ChangeSet-dependent ports with their types. Task 9 extends the fakes and enforces the composed authority boundaries.
- Task 10 extends Task 9's tests over real specimen bytes and uses Task 5's checkout identity isolation. Task 11 uses Tasks 2, 3, 6, 9 and 10 to verify qualified artifacts, wheel, CLI, boundary and fixtures together. Task 12 depends on Tasks 1, 6, 10 and 11 for policy, observed CLI, fixture and verified commands.
- Task 13 (structure) depends on Tasks 5 and 7 for `NoteId`, hashes and paths. Task 14 (index fingerprints and protocols) depends on Task 13. Task 15 (retrieval/escalation) depends on Tasks 13 and 14. Task 16 (context) depends on Tasks 13–15. Task 17 (provider metadata and ADR) depends on Tasks 7, 14 and 15. Task 18 (verification) depends on Tasks 13–17 and re-runs Tasks 2, 11 and 12 gates without adding dependencies.

## Tasks

### Phase 1: Decisions and toolchain

- [x] Task 1: Record architecture and threat boundaries ([details](phase-01-decisions-and-toolchain.md#task-1-record-architecture-and-threat-boundaries))
- [x] Task 2: Qualify pinned Linux dependencies ([details](phase-01-decisions-and-toolchain.md#task-2-qualify-pinned-linux-dependencies)) (depends on 1)
- [x] Task 3: Bootstrap installable CLI package ([details](phase-01-decisions-and-toolchain.md#task-3-bootstrap-installable-cli-package)) (depends on 2)

### Phase 2: Linux runtime discovery and diagnostics

- [x] Task 4: Define results and redacted diagnostics ([details](phase-02-linux-runtime.md#task-4-define-results-and-redacted-diagnostics)) (depends on 3)
- [x] Task 5: Discover isolated XDG and vault paths ([details](phase-02-linux-runtime.md#task-5-discover-isolated-xdg-and-vault-paths)) (depends on 4)
- [x] Task 6: Deliver read-only doctor diagnostics ([details](phase-02-linux-runtime.md#task-6-deliver-read-only-doctor-diagnostics)) (depends on 3, 4, 5)

### Phase 3: Provider and approval contracts

- [x] Task 7: Define typed records and provider ports ([details](phase-03-provider-and-approval-contracts.md#task-7-define-typed-records-and-provider-ports)) (depends on 4, 5, 6)
- [x] Task 8: Define immutable changes and the approval seam ([details](phase-03-provider-and-approval-contracts.md#task-8-define-immutable-changes-and-the-approval-seam)) (depends on 7)
- [x] Task 9: Enforce boundaries and exercise a fake compiler flow ([details](phase-03-provider-and-approval-contracts.md#task-9-enforce-boundaries-and-exercise-a-fake-compiler-flow)) (depends on 7, 8)

### Phase 4: Portable specimens and offline verification

- [x] Task 10: Build representative portable vault fixtures ([details](phase-04-fixtures-and-offline-ci.md#task-10-build-representative-portable-vault-fixtures)) (depends on 5, 9)
- [x] Task 11: Run reproducible network-isolated Linux CI ([details](phase-04-fixtures-and-offline-ci.md#task-11-run-reproducible-network-isolated-linux-ci)) (depends on 2, 3, 6, 9, 10)
- [x] Task 12: Publish usage and workflow documentation ([details](phase-04-fixtures-and-offline-ci.md#task-12-publish-usage-and-workflow-documentation)) (depends on 1, 6, 10, 11)

### Phase 5: HHKR foundation contracts (retrofit)

- [x] Task 13: Define canonical-note versus structural-node identity and document tree contracts ([details](phase-05-hhkr-foundation-contracts.md#task-13-define-canonical-note-versus-structural-node-identity-and-document-tree-contracts)) (depends on 5, 7)
- [x] Task 14: Define derived index protocols and invalidation fingerprints ([details](phase-05-hhkr-foundation-contracts.md#task-14-define-derived-index-protocols-and-invalidation-fingerprints)) (depends on 13)
- [x] Task 15: Define grounded retrieval results and adaptive L0–L3 policy ([details](phase-05-hhkr-foundation-contracts.md#task-15-define-grounded-retrieval-results-and-adaptive-l0l3-policy)) (depends on 13, 14)
- [x] Task 16: Define context budget, expansion limits and deduplication contracts ([details](phase-05-hhkr-foundation-contracts.md#task-16-define-context-budget-expansion-limits-and-deduplication-contracts)) (depends on 13, 14, 15)
- [x] Task 17: Record provider metadata boundaries and the HHKR ADR ([details](phase-05-hhkr-foundation-contracts.md#task-17-record-provider-metadata-boundaries-and-the-hhkr-adr)) (depends on 7, 14, 15)
- [x] Task 18: Reconcile HHKR foundation verification and downstream handoff ([details](phase-05-hhkr-foundation-contracts.md#task-18-reconcile-hhkr-foundation-verification-and-downstream-handoff)) (depends on 13–17)

## Commit Plan

- **Commit 1** (Tasks 1–3): `feat: establish architecture and bootstrap the offline CLI`
- **Commit 2** (Tasks 4–6): `feat: add isolated Linux runtime diagnostics`
- **Commit 3** (Tasks 7–9): `feat: define compiler ports and enforce approval boundaries`
- **Commit 4** (Tasks 10–12): `test: qualify the foundation with offline Linux CI and vault fixtures`
- **Retrofit Commit 5** (Tasks 13–18): `feat: define HHKR retrieval foundation contracts`

## Risks and Guardrails

- **Policy vs. SQLite:** record and gate the real conflict; no dependency or test-layer workaround that loads unapproved SQLite. Keep 01 runnable on a qualified path without it.
- **Overconfidence in structural controls:** static rules and injected fakes constrain supported adapters; 05 must prove real path safety, race handling and recovery. Human review remains the final authority for loss of meaning.
- **Premature platform/dependency expansion:** no "latest" installs or unmeasured parser/model adoption; use bounded local work, exact closure evidence and small fixture-first verification.
- **Roadmap drift:** seven provisional slots must be reconciled against real plan artifacts before downstream execution; protect the settled foundation contracts.

## Retrofit Verification Evidence (2026-12-07)

- `python -m pytest -q` → 185 passed, 2 skipped (the two skips are the CI-only installed-origin and no-SQLite assertions; offline, `TMPDIR=/tmp/opencode/pytest-tmp`).
- `python -m ruff check src tests tools` → passed; `ruff format --check` → 52 files formatted.
- `python -m mypy` → no issues in 22 source files.
- `python -m build --no-isolation --outdir /tmp/opencode/dist-v1-01` → wheel and sdist built.
- `kb --help` → 0; `kb version` → `0.1.0`; `kb --version` → `0.1.0`; `kb doctor --json` → 0 with optional capabilities skipped.
- `git diff --check` → 0; `git symbolic-ref --short HEAD` → `main`.
- `tools/check_dependencies.py --phase installed --platform linux-x86_64-cpython312` → NOT RUN as a qualified gate: the developer venv reports pre-existing `pip` version drift and an unapproved `PyYAML` extra. No dependency was added or changed by this retrofit; the operator-provisioned wheelhouse is required for the real artifacts/installed gate.
- The `unshare`/systemd CI demonstration was not run in this environment; run it with the qualified wheelhouse before release evidence.
- Post-verify remediation: deterministic Hypothesis profile, installed-gate dependency-closure comparison, `kb --version` `INSTALL_INVALID` fallback, CI in-process installed-origin/coverage/non-SQLite assertions, and the v1-02 handoff were added.

## Downstream Handoff

- **Next planning command:** `/aif-plan v1-02-vault-source-ingestion`
- **Scope:** read-only vault inventory, lossless Markdown/metadata, UUID diagnostics and
  reviewed migration drafts; no canonical apply. The slot is titled "Vault identity and
  Obsidian format" in the dependency graph.
- **Preflight:** verify Tasks 1–18, then re-run the qualified gates before implementation:
  - `tools/check_dependencies.py --phase artifacts --platform linux-x86_64-cpython312 --wheelhouse "$KB_WHEELHOUSE"`
  - `unshare --user --map-root-user --net -- bash ci/check-linux.sh "$KB_PLATFORM" "$KB_WHEELHOUSE"`

| Retrofit requirement | Status | Evidence |
|---|---|---|
| Canonical note versus structural-node identity | PASS | `NoteId`/`StructuralNodeId`; `tests/unit/test_identity.py`, `test_structure.py` |
| Document tree, spans and UTF-8/CRLF fidelity | PASS | `DocumentTree`, `SourceSpan`, `detect_newline_style`; `test_structure.py` |
| Derived index protocols and invalidation | PASS | `IndexFingerprint`, index Protocols; `test_indexes.py` |
| Grounded retrieval and explicit abstention | PASS | `RetrievalCandidate`/`RetrievalResult`; `test_retrieval_contracts.py` |
| Context budgets, expansion and deduplication | PASS | `ContextBudget`/`ContextBundle`; `test_context_contracts.py` |
| Provider metadata and optional boundaries | PASS | `EmbeddingModelInfo`, `ProviderManifest`; `test_provider_metadata.py` |
| No canonical writer reachable from retrieval/parser | PASS | `tests/architecture/test_write_boundary.py`, `test_retrieval_boundaries.py` |
| Qualified dependency and network-isolated CI gates | NOT RUN | Current venv has `pip` drift and an unapproved `PyYAML` extra; wheelhouse and namespace demonstration remain operator steps |

## Definition of Done

- Offline installed wheel passes help, version and doctor in a fresh Linux venv; installed module origin is verified, and Linux CI, lint, strict types, unit/property/integration/architecture tests and coverage gates pass on the qualified profiles. Scheduled results are tied to a specific archived `main` commit.
- ADRs and threat model agree with the tested contracts, UUIDv4 policy, canonical owner, revision checks, user approval boundary, license decisions and eight-slot dependency graph.
- Exact-artifact SPDX inventory and compatibility evidence exist for the qualified closure; unresolved dependencies fail the gate. SQLite/release decisions remain visible where applicable.
- Canned source-to-approval-to-index demonstration runs offline over the vault fixture, leaves its bytes unchanged, and proves gate enforcement. Direct vault writes and later business logic are absent from the foundation deliverable.
- Documentation checkpoint is satisfied. Git remains enabled on `main`, with only local implementation commits if subsequently authorized.
- HHKR foundation contracts are documented in ADR 0006 and implemented as pure domain values/Protocols; L0/L1 work without an LLM, optional L2/L3 are gated, and v1-02 can build the AST/tree without another foundation rewrite.

## Offline Demonstration

After implementation, provision a qualified CPython and approved local wheelhouse, then run `unshare --user --map-root-user --net -- bash ci/check-linux.sh "$KB_PLATFORM" "$KB_WHEELHOUSE"`. The script builds and installs the wheel, exercises `kb --help`, `kb version` and `kb doctor --json` in a fresh runtime venv, and verifies refusal and fake approval on the rich specimen plus two clones of a local bare Git remote. It emits test, coverage and SPDX results; no actual canonical content is changed.
