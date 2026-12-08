<!-- aif:plan-mode:ultra -->
# Ultra Implementation Plan: Retrieval, compiler quality and open-source alternatives evaluation

Mode: ultra  
Plan ID: `v1-07-evaluation-quality-benchmarks`  
Branch: `main`  
Created: 2026-12-08  
Status: **READY** — FTS5 admission confirmed by ADR 0009; predecessor gates are revalidated at the implementation revision before Task 1.

## Original Request
v1-07-evaluation-quality-benchmarks

# Knot Base v1 / v1-07-evaluation-quality-benchmarks

Planning task: **Retrieval, compiler quality and open-source alternatives evaluation**.
Use the exact plan ID `v1-07-evaluation-quality-benchmarks`.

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
- Use **ULTRA mode only**. Generate a genuine AI Factory ultra bundle at `.ai-factory/plans/<EXACT_PLAN_ID>/index.md` plus `phase-NN-*.md` and the required ULTRA marker, using the installed skill's format. Do not flatten to a single conventional plan.
- Exact ID has already been specified in the first line. Make the canonical description slug and output directory **exactly that ID**; no `feature-` prefix, no autogenerated sequential prefix, no alternative name. If generation produces a different name, correct it before completing.
- This command is planning only. Inspect actual repository structure, existing `.ai-factory` context, code and tests; give file-level implementation steps and concrete contracts without pretending code exists. Do not implement tasks or create branches.
- Default preferences unless repo/project rules explicitly require stricter settings: tests=yes (failure, property-based and integration tests where relevant); logging=verbose development logs but redacted; docs=yes; incremental commits on `main` during eventual implementation; methodology=TDD for security-critical code, otherwise explicit tests and deterministic behavior; ask no redundant questions when these defaults answer them.
- Clearly enumerate dependencies on earlier numbered v1 plans and verification gates; do not duplicate or silently reimplement their work. If previous plan is missing/incomplete, label a preflight blocker and limit this plan to design, rather than claiming implementation readiness.
- Every phase must specify affected modules/files, data contracts, ordering, edge cases, error handling, acceptance tests, Linux commands, licensing checks, performance and security boundaries. List **in scope**, **out of scope**, risks, definition of done, and a small offline demonstration.


> **Preflight for this numbered plan:** `v1-01-project-foundation-architecture` has already been implemented and must first be reconciled using `v1-01-existing-plan-and-implementation-retrofit.md`. Before planning, inspect the real code and verified v1-01 contracts. Do not assume HHKR APIs or tests exist simply because they appear in an earlier planning prompt. If the retrofit is missing, state a specific blocker and produce a conditional implementation plan rather than claiming the foundation is ready.

## Dependencies
Requires retrieval and knowledge compiler outputs (04, 05), provenance (03), source fixtures (02) and safe review controls (06). Evaluation must not require network or paid APIs to run baseline tests.

## Goal
Build an evidence-based evaluation harness to quantify the actual value of hybrid retrieval, knowledge refactoring, local embeddings and graph-based techniques, and justify future adoption of external FOSS tools instead of integrating many untested frameworks.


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

1. Add a **controlled six-arm retrieval study** using identical corpora, queries, relevance labels and comparable budgets: A fixed-size chunks+dense embeddings, B structural chunks+dense embeddings, C PageIndex-style vectorless tree selection (only where an open/usable adapter exists), D structural+dense+parent-child expansion, E D+BM25 lexical fusion, F E+bounded graph expansion. Label every unimplemented arm `NOT TESTED` and do not silently substitute methods while retaining its label.
2. Include important ablations **B vs D** (incremental value of hierarchy), **E vs F** (value of graph expansion), L0 vs L1, and optional L2 reasoning on long-source questions. Record full indexing cost separately from per-query inference cost; don't judge the winner solely by Recall@K.
3. Use synthetic but representative rich Markdown fixtures with UUIDv4, hierarchical headings, RU/EN text, tables, Mermaid, formula/code, image attachments, cross-note evidence and deliberate non-answers. Test short notes, long documents and cross-document multi-hop queries.
4. Collect Recall@K, Precision@K, nDCG, MRR, context coverage/redundancy, evidence/citation accuracy, answer correctness or grounded abstention, user edits, input/output tokens, query calls, latency, RAM and disk. Estimate cost per **correct grounded answer**, not merely per returned match.
5. Enforce equal model/version/corpus snapshots, reproducible seeds where possible, no cross-arm indexing leakage, licensing checks for models/tool adapters, local-only baseline and explicit run receipts. Provenance of reference judgments must be documented.
6. Evaluate false links and compilation loss separately from retrieval. Track source element coverage, exact table/figure retention, generated claims unsupported by original source, graph precision and change approval correctness.
7. Predefine decision criteria for enabling document-level embeddings, rerankers, L2 tree reasoning, graph expansions and RAPTOR-like clustering; disable any strategy whose measured quality/cost trade-off is unfavorable.

## Additional acceptance checks

- Produce an evidence-backed table comparing every runnable arm with exact configuration, command and corpus revision; do not invent results for optional unavailable third-party packages.
- A report shows the B→D and E→F differences where both arms are available and states uncertainty/sample size; tokenizer and hardware are included in reproducibility receipts.

## Required scope
1. Define a versioned, reproducible, Git-trackable evaluation corpus of small/medium mixed RU/EN Obsidian Markdown files, long rich articles with tables/images/Mermaid/equations, source evidence, contradictory versioned claims and clear 'no answer' queries. Include informed license/redistribution checks for test material; prefer self-authored synthetic sources.
2. Create a sealed human-checked query/evidence benchmark with gold note UUIDs, section spans, relevant relation paths and abstention cases. Prevent test answer leakage into retrieval prompt/cache. Require exact corpus hash and model/index version in receipts.
3. Implement deterministic retrieval metrics Recall@k, Precision@k, MRR and nDCG as meaningful, plus multi-hop path precision, source citation correctness, latency percentiles and local storage. Explain when each metric is meaningful.
4. Implement **knowledge compiler** metrics: block/table/image/code/formula retention, coverage maps, entity/relation precision on labelled examples, duplicates introduced, appropriate CREATE/ENRICH/LINK/RECONCILE/SKIP decisions, falsified facts, changed numeric values, post-review corrections and cost per integrated source.
5. Add read-only comparative adapters/spikes if licensing and feasibility permit: QMD versus native FTS5 and FTS5+local embeddings; PageIndex for long-source-level search; one graph extractor among Graphify/Cognee/LightRAG; compare structured Docling/MarkItDown import fidelity when applicable. Avoid a dependency explosion and keep unimplemented candidates listed as explicitly NOT TESTED.
6. Prefer local CPU/GPU model evaluations first; optional API runs permitted only with user opt-in, strict budget and exclusion of personal vault content. Record exact model ID, inference hardware, token usage, dimensions and times; no fabricated scores or implied superiority.
7. If useful, wrap RAGAS via optional FOSS licensed evaluation adapter for faithfulness/context metrics, but baseline metrics must not depend on RAGAS or Langfuse. Langfuse only optional export, off by default.
8. Add CLI `kb eval run`, `kb eval report`, `kb eval compare` and human-readable Markdown/JSON reports with traceability to corpus, code revision, settings and evidence.
9. Establish go/no-go thresholds focused on non-regression and fidelity, not superficial chatbot fluency; predefine follow-up actions for poor graph quality or substantial embedding gains.
10. Include stress and safety runs for missing assets, Git-stale proposals, invalid UUID, long tables, malformed links, data leakage, injected source instructions and crash-recovery. Evaluation should exercise confirmed safety gates.

## Out of scope
Training a foundation model, production telemetry service, fully adopting every candidate, claiming arbitrary performance numbers, requiring proprietary evaluation services.

## Acceptance criteria
- Fully offline baseline evaluation executes deterministically and emits versioned JSON + readable Markdown reports.
- A reproducible test differentiates missing evidence from an incorrect answer and flags corrupt/lost table values and missing images.
- Benchmarks compare at least lexical and lexical+graph; optional embedding score included only if open local model configured and actually evaluated.
- Reports explicitly label each candidate as evaluated, deferred, license-blocked or not tested; thresholds based on observed evidence.
- RAGAS/Langfuse are not required to install/run v1.

## Settings

- Testing: yes — TDD for isolation, readers/publishers and safety boundaries; deterministic unit, property, integration, and installed CLI tests.
- Logging: verbose — structured DEBUG to stderr, opaque identifiers, counts and budgets, no raw input, credentials, diffs or device paths.
- Docs: yes — mandatory `/aif-docs` checkpoint.
- Git enabled, `git.create_branches: false`, `workflow.plan_id_format: slug`; implementation commits local and incremental on `main`, without AI trailers.

## Roadmap Linkage

Milestone: "v1-07 — Optional providers and comparative benchmarks"  
Rationale: this plan owns synthetic comparative evidence and conditional provider qualification; v1-08 owns Linux/multi-device release convergence.

## Preflight and upstream verification

| Prerequisite | Verified seam and exit condition |
|---|---|
| [v1-01 foundation](../v1-01-project-foundation-architecture/index.md) | [Named retrofit](../../../docs/v1-01-existing-plan-and-implementation-retrofit.md) exists: historical conditional local pass. Verified real `NoteId`/`StructuralNodeId`, `ContentHash`, `SourceSpan`, `DocumentTree`, `IndexFingerprint`, guarded reads, schema/port tests and capability bundles. No HHKR implementation inferred from interfaces. Retrofit's old milestone numbering and `NOT_ADOPTED` SQLite status are historical; use current roadmap/ADR. |
| [v1-02 ingestion](../v1-02-vault-source-ingestion/index.md) | [Handoff](../../../docs/v1-02-v1-03-handoff.md), Markdown parser/IR, source manifests, assets and structural trees checked via `ci/check-v1-02.sh`. PDF/DOCX remain unavailable unless separately qualified. |
| [v1-03 provenance](../v1-03-knowledge-model-provenance/index.md) | [Handoff](../../../docs/v1-03-v1-04-handoff.md), `load_knowledge_snapshot`, `validate_evidence`, `InMemoryKnowledgeGraph`; `ci/check-v1-03.sh`. Current and historical anchors, confirmed typed relationships and inert candidates are distinct. |
| [v1-04 retrieval](../v1-04-hybrid-knowledge-retrieval/index.md) | `build_retrieval_snapshot`, `RetrievalQueries`, `BudgetedContextBuilder`, native FTS5 and bounded graph; `ci/check-v1-04.sh`. Existing tool/13 judgments serve as development regression evidence only. Real dense, PageIndex, QMD and L2 answers are unqualified, not implementation prerequisites for lexical baseline. |
| [v1-05 compiler](../v1-05-knowledge-compilation-refactoring/index.md) | `CompilerService`, lineage and draft verification, [handoff](../../../docs/v1-05-v1-06-handoff.md); `ci/check-v1-05.sh`. Consume output bytes and validated manifests, not self-attested retention. |
| [v1-06 review](../v1-06-changeset-approval-safety/index.md) | Real `kb proposals`, `apply`, `recover` and sole `VaultChangeApplier`; `ci/check-v1-06.sh` passes at the pinned preflight revision. `220b795` adds the subprocess EDIT crash matrix, committed finalization and interrupted rollback checks; it does not establish interrupted MOVE/ARCHIVE restoration. Re-pin if `main` advances and record which interrupted operations are actually verified. Any required missing/incomplete safety behavior blocks affected qualification and goes back to v1-06. |
| Qualified platform and release | **NOT RUN**: operator wheelhouse, dependency artifacts, installed SBOM and network-isolated installed Linux CI; optional model/runtime/adapters also unqualified. First-party CC0-1.0 OSI public-release claim remains unresolved. These are distinct from local capabilities. |

**Observed:** On `5b6c9d381d51657572f8c99dd38047b4b154b8cf`, CPython 3.12.14, 764 passed and 2 release-only skips, Ruff lint/format and strict mypy green, and offline demos 02–06 passed. The initial `d636e00` check separately confirmed `kb doctor --json` → FTS5 `ok`; its committed archive checks reproduced 749 local passes and 2 qualified skips. Current `kb --help` has no `eval`; all v1-07 paths are planned, not present. No v1-07 scores or candidate qualification are claimed.

**Resolved policy decision (owner, 2026-12-08):** [ADR 0009](../../../docs/adr/0009-sqlite-fts5-admission.md) remains the narrow, accepted exception for this baseline: official SQLite/FTS5 shipped with CPython's `sqlite3` is admitted as independently verified public-domain software. `.ai-factory/RULES.md` already records that admission, so the native lexical/graph baseline may run unchanged and the plan no longer treats the bundle as design-only. No exception is assumed for any new tool, dependency, runtime, model or tokenizer; each still needs its own exact-artifact licence and isolation evidence. The existing checked-out baseline was inspected and tested as predecessor evidence.

**Execution gate:** Pin reviewed `main` SHA, reconcile display/docs drift with the numbered ownership in the roadmap, rerun matched tests/demos on that SHA (`.venv/bin/python -m pytest -q`, `.venv/bin/python -m ruff check src tests tools`, `.venv/bin/python -m ruff format --check src tests tools`, `.venv/bin/python -m mypy`, `for n in 02 03 04 05 06; do bash "ci/check-v1-$n.sh" || exit; done`). For release, with an operator-supplied wheelhouse, run `.venv/bin/python tools/check_dependencies.py --phase artifacts --platform linux-x86_64-cpython312 --wheelhouse "$KB_WHEELHOUSE"` and `unshare --user --map-root-user --net -- bash ci/check-linux.sh linux-x86_64-cpython312 "$KB_WHEELHOUSE"`; CI includes installed closure/SBOM. Record failing or unrun gates; do not reimplement predecessor features.

## Requirements Reconciliation

Authority: Original Request and project rules for v1-07 policy, current roadmap for numbering, and verified code/docs for API availability. The ADR 0009 conflict is resolved above for the native baseline only. Historical retrofit statements and stale help in `.ai-factory/DESCRIPTION.md` do not establish current capabilities. No separate research artifact influenced this bundle.

| Decision / supported combination | Source path and section | Verification evidence |
|---|---|---|
| Sealed synthetic smoke/medium; valid vs invalid/stale bundle and XDG overlap | Original Request HHKR 3, 5; Required 1–2; `.ai-factory/RULES.md` | Independent public/label digests and outer manifest pin, separate scorer projection, `test_eval_isolation.py`. No writes or published receipt on unsafe overlap. |
| Same native lexical settings ± graph, and L0 vs L1; optional A–F and L2 | Original Request HHKR 1–2; `docs/retrieval.md`; ADR 0006 | Native cohort model-free under the FTS5 decision; assert equal logical generation and independently built writable stores. Optional unqualified arms remain `NOT TESTED`. |
| Answer supported, incorrect, unsupported or legitimately absent; typed temporal evidence | Original Request HHKR 4, 6; `docs/knowledge-model.md` | Test exact evidence, answer state separation and same blinded rubric across arms. |
| Compiler dry-run; separately qualified v1-06 approved/refused/recovered scratch cases | Original Request Required 4, 10; `docs/compiler.md`; `docs/approval-and-recovery.md` | Read-only Atlas run and exact restored hashes; no approval or canonical write in normal evaluation. |
| Baseline local; qualified optional local; remote separate and explicit | Original Request Required 5–7; `.ai-factory/RULES.md`; `docs/dependencies.md` | No-network receipt and install; candidate gate before any execution, optional bounded consent path only. |
| Verified report/compare vs incompatible or partial receipts | Original Request Required 8–9 | Recompute deterministic scores from stored safe projections, bind installed package identity to archive/wheel in qualified CI, reject incompatible evidence and preserve candidate reasons. |

## Architecture and Decisions

- Evaluation is an offline read/analysis workflow wired in `bootstrap.py`. Domain records and scoring remain stdlib-only; evaluation never gets write, permit, approval or ambient network capabilities. The sole authority for canonical knowledge is the approved Git Markdown vault and `.knowledge/`; trees, vectors, SQLite, caches and reports are derived XDG data. `DocumentTree` and `KnowledgeGraph` remain separate structures and namespaces.
- Use origin-byte evidence and fixed judgment hashes throughout. Do not turn headings into canonical notes, add unreviewed relations, migrate UUIDs, or trade rich information for summary scores. Source/citation fidelity and human editorial judgment are evaluated separately.
- Production search behavior and the controlled experimental profiles are reported separately. The native lexical pair can run offline regardless of local embedding/LLM availability. L2/L3, reranking, document embeddings and candidate packages remain off unless specifically measured and subsequently authorized.

## In Scope

- Versioned Git-tracked synthetic fixtures, sealed human-gold outcomes, native and six-arm comparison, reproducible scores and operational telemetry, compiler and approval fidelity, stress/defensive qualification, CLI, reports, candidate evidence/decision rules and documentation.

## Out of Scope

- Training models, default external services/telemetry, personal vault benchmarking, bulk framework adoption, production retrieval/compiler/approval behavior redesign, SQLite sync, v2 Obsidian UI/editor, v1-08 Git convergence, or unmeasured claims.

## Risks

- Judgments can leak or overfit public fixtures: isolate scorer artifacts and freeze profiles and a held-out seal before scoring.
- Graph inputs, costs and stochastic outcomes can confound improvements: co-locate identical budgets, report omissions and sample sizes, distinguish measured and exploratory claims.
- A lab test can overstate semantic or recovery guarantees: exact byte checks and human review count separately; publish safety claims only for confirmed paths and tested revisions.

## Phase Index

1. [Phase 1: Corpus and trust boundary](phase-01-corpus-and-trust.md) — Tasks 1–2
2. [Phase 2: Retrieval study and measurements](phase-02-retrieval-study.md) — Tasks 3–4
3. [Phase 3: Compiler fidelity and safety](phase-03-compiler-and-safety.md) — Tasks 5–6
4. [Phase 4: CLI, evidence reports and candidate admission](phase-04-cli-and-admission.md) — Tasks 7–8

## Cross-Phase Dependencies

- Task 2 depends on 1 (frozen manifest and labels). Task 3 depends on 1 and 2 (isolated public dataset and worker input). Task 4 depends on 3 (traces to score).
- Task 5 depends on 1, 2 and 4 (corpus, isolation and metric envelopes). Task 6 depends on 2 and 5 (disposable fixtures and compiler observations).
- Task 7 depends on 3, 4, 5 and 6 (profiles, scoring and safety observations). Task 8 depends on 7 (candidate/decision evidence and CLI publishing).

## Tasks

### Phase 1: Corpus and trust boundary
- [ ] Task 1: Define the corpus and sealed judgments ([details](phase-01-corpus-and-trust.md#task-1-define-the-corpus-and-sealed-judgments))
- [ ] Task 2: Isolate judgment data from workers ([details](phase-01-corpus-and-trust.md#task-2-isolate-judgment-data-from-workers)) (depends on 1)

### Phase 2: Retrieval study and measurements
- [ ] Task 3: Implement the arm controls ([details](phase-02-retrieval-study.md#task-3-implement-the-arm-controls)) (depends on 1, 2)
- [ ] Task 4: Score evidence and operational cost ([details](phase-02-retrieval-study.md#task-4-score-evidence-and-operational-cost)) (depends on 3)

### Phase 3: Compiler fidelity and safety
- [ ] Task 5: Score compiler fidelity independently ([details](phase-03-compiler-and-safety.md#task-5-score-compiler-fidelity-independently)) (depends on 1, 2, 4)
- [ ] Task 6: Exercise review gates on disposable copies ([details](phase-03-compiler-and-safety.md#task-6-exercise-review-gates-on-disposable-copies)) (depends on 2, 5)

### Phase 4: CLI, evidence reports and candidate admission
- [ ] Task 7: Publish reproducible evaluation receipts ([details](phase-04-cli-and-admission.md#task-7-publish-reproducible-evaluation-receipts)) (depends on 3, 4, 5, 6)
- [ ] Task 8: Gate candidate experiments and adoption ([details](phase-04-cli-and-admission.md#task-8-gate-candidate-experiments-and-adoption)) (depends on 7)

## Commit Plan

- **Commit 1** (after tasks 1–4): `feat(eval): add isolated corpus and controlled retrieval scoring`
- **Commit 2** (after tasks 5–8): `feat(eval): publish offline compiler and retrieval evidence`

## Offline Demonstration

After implementation and preflight clearance, `bash ci/check-v1-07.sh` creates an isolated HOME and private XDG directories, with admitted fixture bytes hashed before and after. It runs:

```bash
kb eval run --corpus kb-eval-v1 --bundle "$PWD/tests/fixtures/evaluation/v1" --subset smoke --suite baseline --json
kb eval run --corpus kb-eval-v1 --bundle "$PWD/tests/fixtures/evaluation/v1" --subset smoke --suite baseline --json
kb eval report "$first_run" --format markdown
kb eval report "$first_run" --format json
kb eval compare "$first_run" "$second_run" --format json
```

The script extracts both IDs from the JSON envelopes and asserts zero logical deltas across repeat runs, lexical and lexical+graph rows with independently built stores sharing a logical snapshot, unavailable A–F rows where appropriate, valid citations/abstention, and distinct corrupt-table and missing-image findings for separate scratch test cases. Test-only v1-06 qualification runs separately on synthetic copies; checksum fixture trees and refuse accidental edits. `ci/check-linux.sh` repeats the smoke via explicit wheel-installed `KB_BIN` and `KB_PYTHON` paths and verifies package identity. Qualified archive CI binds the source revision, wheel hash, installed package digest and corpus manifest. No network or model files required.

## Definition of Done

- Preflight policy and current predecessor gates resolved and linked. Future implementation touches only evaluation seams and retains existing behavior and human approval boundaries.
- Offline `run`, `report`, `compare`, and installed smoke pass with exact corpus/evidence binding; same inputs have stable quality output. Reports distinguish measured model/provider/runtime from unavailable, deferred or license-blocked alternatives and include exact commands, configurations, corpus revision, evidence IDs, tokenizer and hardware.
- Native lexical/graph comparison exists; A–F are measured only where exactly runnable. B→D and E→F and L0/L1 report effect sizes and sample/uncertainty where possible. No optional model results fabricated; safety/control failures cannot pass an adoption gate.
- Prove machine-testable preservation, unsupported answer/abstention distinction, exact tables/images, and observed scope of approval/recovery; document remaining human judgment. Record actual test, lint, mypy, docs and release/model qualification statuses separately.
