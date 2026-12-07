<!-- aif:plan-mode:ultra -->
# Ultra Implementation Plan: Knowledge compiler, semantic integration and rich article refactoring

Mode: ultra  
Plan ID / canonical description slug: `v1-05-knowledge-compilation-refactoring`  
Branch: `main` (existing; no branch creation)  
Created: 2026-12-08  
Status: **Implemented locally on `main` at `aa01fbf`, with post-verification remediation applied; local tests, Ruff, strict mypy and `ci/check-v1-05.sh` pass. Qualified release evidence remains operator-run.**

## Original Request
v1-05-knowledge-compilation-refactoring

# Knot Base v1 / v1-05-knowledge-compilation-refactoring

Planning task: **Knowledge compiler, semantic integration and rich article refactoring**.
Use the exact plan ID `v1-05-knowledge-compilation-refactoring`.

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
Requires source AST (02), knowledge schema/provenance (03), retrieval (04), and foundation (01). It must only **draft** proposals; approved application arrives in v1-06.

## Goal
Implement the core differentiator: refactor a rich original article into a coherent, readable **personal encyclopedia** of overview/concept/method/reference notes, preserving tables, images, formulas, code and citations. Integrate ideas into existing knowledge rather than generating indiscriminate atomic notes.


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

1. Use v1-04's **structured retrieval results** to locate related concepts and exact evidence before suggesting CREATE/ENRICH/LINK/RECONCILE/SKIP, rather than sending the entire vault or full parent documents to LLM by default.
2. Perform transformation on **source-aware document blocks**, not blind text segmentation: preserve numbers, comparisons, Markdown tables and alignment, image filenames/bytes, math, fenced code, callouts, Mermaid, references and sequence-dependent instructions. A single source article may become a readable overview + linked concept/method/reference notes.
3. Emit an **element-level transformation map** from original note/source UUID + structural node/source span to output note UUID + target block/anchor, identifying retained, relocated, quoted, synthesized, omitted-with-reason and unresolved material. Unmapped unique source information blocks automatic apply.
4. When generating new notes, assign fresh UUIDv4; when transforming the existing overview, retain its original UUIDv4 if it remains the same conceptual document. Clarify the case where an original article becomes archived source versus a continuing overview; preserve link migration and references.
5. Differentiate original evidence, source author opinion, generated summaries and inferred relationships. Inferred edge candidates do not become verified graph facts unless accepted through plan 06.
6. Use adaptive retrieval cheaply: L0/L1 first, bounded graph or reasoning escalation only when evidence is insufficient. Cap provider calls, token budgets, input document size per stage and retry loops; cache intermediate results with source and model fingerprints.
7. Emit **draft ChangeSets only**, with an explicit target operations manifest and loss-awareness report; leave canonical writes to v1-06. Provide an offline synthetic fixture path when no generative model is available, marking synthetic results correctly.

## Additional acceptance checks

- A rich RU/EN article refactors into an overview plus linked concept/reference notes with original table values, image assets, code, formulas, Mermaid and citations intact and traceable to source spans.
- A modified source block invalidates dependent compilation products without forcing a full unrelated vault regeneration; repeated compile is idempotent under identical inputs and model/settings fingerprints.
- The transformation map identifies any unaccounted content and prevents a false 'lossless' assertion.

## Required scope
1. Define a deterministic compiler pipeline: inspect source manifest -> section/topic segmentation -> classify document/evidence -> retrieve related knowledge -> extract claims/concepts -> resolve entities -> choose `CREATE|ENRICH|LINK|RECONCILE|SKIP` -> propose structure -> construct source-to-output transformation map -> validate -> stage ChangeSet draft.
2. Use a portable LLM provider interface over FOSS HTTP client; support user-configured local OpenAI-compatible inference endpoint and optional DeepSeek-compatible HTTP endpoint, with redaction, explicit opt-in to sending source content, per-call token/cost limits, retry/cancel and JSON-schema validation. No proprietary library or hardcoded cloud dependency; deterministic fake provider for offline tests.
3. Structure-preserving document transformation: generated overview remains a cohesive article; standalone notes only when concept has independent value; preserve important long-form explanations, table values/alignment, image bytes/captions/alt text, embed targets, code fences, Mermaid blocks, formulas and references. Never let LLM invent numerical values from a table or alter code samples without traceable proposal.
4. Create immutable source snapshot and a **coverage/lineage map** from original structural AST blocks to new/retained/archived blocks. Coverage identifies deletions/merges and source blocks without a destination; flag high-risk omissions for manual review. Enforce byte-level preservation of asset attachments and exact data cells where required.
5. Use retrieval to avoid duplicate concepts and prefer enriching existing UUID notes; recommend links, reference tables, MOC and optional Mermaid **derived views**, never require a new note per paragraph or a diagram per concept.
6. Treat extracted facts as candidates with evidence and explicit vs inferred status; make contradiction reconciliation explicit and time/version aware. LLM-generated insights from conversations must be reviewed as hypotheses before publication.
7. Generate and validate a staged multi-file proposal manifest with new UUIDv4 allocations, unchanged existing IDs, old->new link/anchor update map, affected assets, operations and justification, plus machine-readable coverage report; cannot write canonical vault in this plan.
8. Support resumable/cached processing based on source content+asset hashes, compiler prompt/model/version and retrieval snapshot; cheap preview before expensive calls, budget caps and cancel/resume. Separate compiled result from committed notes.
9. Create small tests: article with 2 comparison tables, a diagram image, a formula and links; overlap of old note and new article; contradictory dated claims; mixed RU/EN terms; malicious prompt text; provider timeout/invalid JSON; partially unparsed attachment.
10. Compare relevant **conceptual patterns** from OpenKB, llm-wiki, llm-kb, Cognee/Graphify. Never copy external code or lock runtime to any single candidate without prior FOSS license and real compatibility check.

## Out of scope
Direct writes to vault, unapproved refactorings, automatic bulk rewrite of all notes, web interface, live collaborative editing, mandatory graph/embedding SaaS.

## Acceptance criteria
- On the rich article fixture, create a coherent proposed overview, concept/reference notes and links while retaining complete original numeric tables, embedded images, formulas and code.
- Proposal reports exact per-block lineage/coverage and any information it cannot verify; uncertain/lost content causes an explicit warning or block, never silent approval.
- Existing canonical UUIDs remain; all proposed new notes receive valid UUIDv4; generated backlinks/paths resolve or are explicitly marked pending.
- CREATE/ENRICH/LINK/RECONCILE/SKIP are distinguishable, evidence-backed and idempotent for repeat input; no duplicate new notes on rerun with unchanged state.
- Test fake LLM permits full offline CI; no canonical vault modification occurs until v1-06.

## Settings

- Testing: yes — unit, property, failure, integration, architecture and installed CLI coverage.
- Logging: verbose — redacted structured development diagnostics on stderr.
- Docs: yes — mandatory `/aif-docs` checkpoint.
- Methodology: TDD for write isolation, path/consent controls, validation, persistence and crash boundaries; deterministic tests elsewhere.
- Language: English UI/artifacts; retain technical terms.
- Git: enabled; `main` only; incremental local commits with no AI authorship trailers, no branches, worktrees, PRs or automatic pushes. Plan format: `slug`.

## Roadmap Linkage

Milestone: "none"  
Rationale: The roadmap's `v1-04 — Compiler and proposals` is the thematic match, but its numbering conflicts with the implemented retrieval bundle and the explicit v1-05/v1-06 assignments; this plan must not close or relabel either roadmap milestone.

## Preflight Gates and Dependencies

| Required predecessor | Observed contract and boundary | Local status |
|---|---|---|
| [v1-01 foundation](../v1-01-project-foundation-architecture/index.md) | The named [retrofit](../../../docs/v1-01-existing-plan-and-implementation-retrofit.md) **exists**. Inspected typed UUID/structural IDs, UTF-8 spans, `DocumentTree`, `ContentHash`, guarded/pinned reads, approval and retrieval protocols, and disjoint bootstrap bundles. Foundation has interfaces/fakes for compiler and writer; no production implementations inferred. | PASS locally; historical retrofit's `NOT_ADOPTED` FTS5 statement superseded by ADR 0009. |
| [v1-02 ingestion](../v1-02-vault-source-ingestion/index.md) | `ObsidianMarkdownParser.parse_document`, `build_document_tree`, `SourceManifest`/`ImportCoverage`, `LocalSourceStore`, asset/anchor resolution. [Handoff](../../../docs/v1-02-v1-03-handoff.md) and real Atlas fixture govern exactness. | PASS for Markdown/structured baseline; PDF/DOCX unqualified, coarse HTML lineage design-only. |
| [v1-03 knowledge/provenance](../v1-03-knowledge-model-provenance/index.md) | `load_knowledge_snapshot`, `resolve_entity`, `validate_evidence`, temporal candidate contracts and confirmed-only `InMemoryKnowledgeGraph`; known nonqualifying exact-copy fixture remains negative evidence. [Recorded v1-03→04 handoff](../../../docs/v1-03-v1-04-handoff.md). | PASS locally; no confirmation or knowledge graph writes added. |
| [v1-04 retrieval](../v1-04-hybrid-knowledge-retrieval/index.md) | All baseline tasks implemented locally. `build_retrieval_snapshot`, `RetrievalQueries.search`, `SearchResponse`, `BudgetedContextBuilder`, FTS generation guard and confirmed graph. | PASS for consumed L0/L1 vectorless slice. Real dense inference, QMD and PageIndex remain untested upstream and outside consumed scope. |

**Fresh planning verification on `main`:** `40f6077` initially passed 625 tests with 2 qualification-only skips. A separate working-tree v1-04 remediation appeared during planning; repeat verification passed **647 tests with the same 2 skips**. Ruff lint and formatting passed (178 files on the final run), strict mypy passed (75 source files), `ci/check-v1-02.sh`, `ci/check-v1-03.sh` and `ci/check-v1-04.sh` passed, and `kb doctor --json` reported `fts5: ok`. The v1-04 implementation and remediation records, prior handoff and fresh checks provide local compatibility evidence; they do not close predecessor roadmap milestones or imply a new commit. Task 1 rechecks on the eventual implementation revision. Missing retrofit, missing/incomplete consumed local contract or a failed gate at that revision is a **preflight blocker**: remain at design, return it to its predecessor owner. No such blocker was found for the local vectorless baseline.

**Release only — NOT RUN:** qualified artifact/installed dependency evidence using operator wheelhouse, network-isolated installed CI, and optional runtime/model qualification. Keep those separate from local acceptance; the first-party `CC0-1.0` public-release question is still open.

## Requirements Reconciliation

Authority: the Original Request defines this bundle's ID, compiler behavior and numbered ownership. ADR 0006 and the shipped v1-04 confirm that ownership. `.ai-factory/RULES.md`, accepted ADRs and actual contracts govern invariants. The roadmap, retrofit text, ADR 0003 and architecture summary contain older numbering; keep their safety boundaries and leave ownership artifacts untouched. For existing official SQLite/FTS5, apply the explicit exception in accepted ADR 0009, the working-tree rules remediation, and the request's named FTS5 baseline despite stale `NOT_ADOPTED` references in the roadmap and retrofit. Apply strict OSI/closure checks to any new library or runtime component; this bundle introduces no such dependency.

| Decision / supported combination | Source and material behavior | Verification evidence |
|---|---|---|
| C1 — Existing article, continue, offline default | Original Request HHKR 1–4, ADR 0002/0006. Unique UUID, current snapshot and index; preview persists nothing in compiler storage; stage may emit local draft, same UUID/path and original blob; no provider. | Rich RU/EN article and Atlas fixture; same run stays identical; read staged output and compare vault hashes. |
| C2 — Existing article, explicit archive | Original Request HHKR 3–4, ADR 0002, `ChangeSet` overlap rule. Preserve old UUID and exact bytes at archival sibling; give the overview a fresh identity and check inbound, outgoing and self-links against the virtual result. A known broken reference blocks the archive. | Archive/UUID/byte checks, preserved or blocked self-link, no vacated-path reuse, historical show reads frozen archive bytes. |
| C3 — Staged source, with or without partial coverage | Original Request Required Scope 3–4/7; `domain/sources.py`. Reuse SourceId and original hashes. Render plain text literally; staged Markdown resolves only explicit safe vault-relative asset paths. Coarse HTML, unsupported formats or unaccounted protected data have no actionable draft. An opaque but hash-verified attachment can require review. | Imported Markdown/plain text through the real CLI, inert markup-like text, exact or unresolved asset path, coarse HTML and tamper cases. |
| C4 — Search / ambiguity / escalation | Original Request HHKR 1/5–6 and v1-04 contracts. L0 first, bounded L1 and optional confirmed graph. `CREATE` requires completed exact identity and global lexical checks; incomplete required lookup yields `SKIP`, with source retained. Rank or self-only results do not prove novelty. | Complete versus partial empty/self-only checks, verified potential duplicates, temporal claims, and graph-scope checks. |
| C5 — Explicit inference, no consent / authorized / failure | Original Request Required Scope 2/8; ADR 0004; `.ai-factory/RULES.md`. Local and remote are off by default. No-send preview prepares exact bytes and separate consent per first attempt/retry. Missing consent blocks that attempt, and a changed request needs a matching digest. | Fake transport; absent or stale consent, first-attempt-only vs retry consent, timeout/cancel, malicious and malformed output, and budget caps. |
| C6 — Resume, stage failure, no-op or blocked | Original Request Additional acceptance and HHKR 7; v1-01 `ChangeSet` and v1-02 derived store. Resume checks live inputs; on uncertain pointer write, reconcile the verified head under lock. No empty/original-only no-op or actionable blocked proposal. | Failure before/after pointer rename, single version on retry, corrupted blobs/reports and edited source blocks. |
| C7 — Historical or current draft inspection | Original Request HHKR 7 and Required Scope 7–8. Preview/show use an existing-root reader without creating/chmodding XDG paths. Show provides bound report and per-note verified Markdown through explicit JSON selectors, with applicability separate from readability. | CLI demo of report and note selectors, missing/unsafe XDG roots, stale historical read with edited live note, corrupt payload refusal. |

## Architecture and Decisions

- **In scope:** compilation for a selected rich article or staged source, virtual Markdown refactoring, structural/lexical/confirmed-graph evidence, typed decision and lineage records, local checkpoint/draft storage, optional bounded inference, Linux CLI/docs/tests.
- **Out of scope:** canonical writes or read/write apply workflow; review and permit minting, journal/recovery, migrations of invalid UUIDs or live provenance, automatic vault-wide rewrite, new parsers/index algorithms/model weights or framework adoption, Git sync changes, general L2/L3 retrieval, web/GUI/ACP/MCP/plugin implementations, binaries and mandatory services.
- **Data flow:** pinned read snapshot → v1-02 block/inline groups → classification, v1-04 exact citations and v1-03 entity resolution → evidence-backed decisions → source-aware assembly → virtual parse/link and lineage verification → immutable XDG draft. Markdown and confirmed `.knowledge` remain authoritative; lexical/structural/semantic/graph indexes stay derived. A candidate's presence in a graph projection confers no authority.
- **Identity and review:** continue keeps old UUID and path, archive keeps old UUID with exact archived bytes and creates a fresh overview identity. Use content-addressed originals and path/hash/UUID manifests. Bind richer coverage metadata to the existing ChangeSet digest; keep v1-06 responsible for approval, last-moment preflight, transactional writes, recovery and canonical publication.
- **Performance:** one subject at a time; protected source spans, bounded query budgets, no implicit rebuild, local lock per subject, independent cache keys for reusable stages and exact final revision binding. Keep no full vault/model transcript in prompts and no time-derived proposal digests. Optional confirmed graph expansion and inference are separately gated; deferred L3 returns explicit unsupported/insufficient evidence.
- **Threats:** malicious source/provider text remains inert, exact spans and allowed IDs are verified, XDG cannot overlap vault, adapter credentials never enter logs or proposal storage, and symlink, stale checkout and ambiguous link cases fail closed. Byte equality proves limited mechanical properties; the review report carries uncertainty.

## Conceptual Comparison

These are public design references; no source, framework, runtime, weight or SDK is incorporated or admitted. Task 12 records the comparison with the project's dependency policy.

| Reference | Pattern relevant to Knot Base | Plan decision |
|---|---|---|
| [OpenKB](https://github.com/VectifyAI/OpenKB) | Separate compile steps for deciding whether concepts should be created, updated or linked. | Use a typed action stage after bounded retrieval; keep exact-source coverage and canonical publication independent of generation. |
| [llm-wiki](https://github.com/nvk/llm-wiki) | Separate source ingestion, compilation and audit of a persistent wiki. | Keep an original/evidence layer and an independently validated coverage artifact; no required agent harness or generated wiki publication. |
| [llm-kb](https://github.com/DeltaXY-AI/llm-kb) | Document-to-linked-wiki workflow over a growing local knowledge base. | Optimize for incremental source-driven drafts and intentional human review; query/answer loops never silently update canonical notes. |
| [Cognee](https://docs.cognee.ai/python-api/cognify) / [Graphify](https://github.com/safishamsi/graphify) | Staged entity/relation extraction and derived graph navigation; structural extraction can be separated from inferred relations. | Keep v1-03 confirmed facts and candidate edges distinct; use v1-04 graph selectively without requiring a framework, graph DB or extra extraction pass. |

## Phase Index

1. [Phase 1: Preflight, snapshots and cache](phase-01-preflight-snapshots-and-cache.md) — Tasks 1–3
2. [Phase 2: Grounded semantic planning](phase-02-grounded-semantic-planning.md) — Tasks 4–6
3. [Phase 3: Rendering, lineage and draft publication](phase-03-render-lineage-and-draft.md) — Tasks 7–9
4. [Phase 4: CLI, offline acceptance and handoff](phase-04-cli-offline-acceptance-and-handoff.md) — Tasks 10–12

## Cross-Phase Dependencies

- Task 4 uses Task 2's source spans and Task 3's valid cache path; Task 5 classifies Task 4 results and Task 6 supplies optional suggestions to Task 5's pure decision API.
- Task 7 combines Task 5/6 decisions with Task 3 identity allocations; Task 8 validates Task 7's exact rendered targets against Task 2's immutable source.
- Task 3 delivers read-only lookup, allocation/blob/lock/pointer primitives without depending on the draft codec. Task 9 uses them to publish Task 7/8's verified outputs, allocate versions, and reconcile an uncertain commit.
- Task 10 orchestrates Task 6 opt-in inference and Task 9 draft publication or lookup; Tasks 11/12 verify and document that concrete CLI.

## Tasks

### Phase 1: Preflight, snapshots and cache
- [x] Task 1: Verify predecessor contracts ([details](phase-01-preflight-snapshots-and-cache.md#task-1-verify-predecessor-contracts))
- [x] Task 2: Freeze compiler inputs ([details](phase-01-preflight-snapshots-and-cache.md#task-2-freeze-compiler-inputs)) (depends on 1)
- [x] Task 3: Store resumable checkpoints ([details](phase-01-preflight-snapshots-and-cache.md#task-3-store-resumable-checkpoints)) (depends on 2)

### Phase 2: Grounded semantic planning
- [x] Task 4: Retrieve exact evidence for topic groups ([details](phase-02-grounded-semantic-planning.md#task-4-retrieve-exact-evidence-for-topic-groups)) (depends on 2, 3)
- [x] Task 5: Choose semantic integration actions ([details](phase-02-grounded-semantic-planning.md#task-5-choose-semantic-integration-actions)) (depends on 4)
- [x] Task 6: Gate optional inference requests ([details](phase-02-grounded-semantic-planning.md#task-6-gate-optional-inference-requests)) (depends on 4, 5)

### Phase 3: Rendering, lineage and draft publication
- [x] Task 7: Render anchor-safe drafts ([details](phase-03-render-lineage-and-draft.md#task-7-render-anchor-safe-drafts)) (depends on 3, 5, 6)
- [x] Task 8: Validate element-level lineage ([details](phase-03-render-lineage-and-draft.md#task-8-validate-element-level-lineage)) (depends on 2, 7)
- [x] Task 9: Publish immutable local proposals ([details](phase-03-render-lineage-and-draft.md#task-9-publish-immutable-local-proposals)) (depends on 3, 7, 8)

### Phase 4: CLI, offline acceptance and handoff
- [x] Task 10: Expose compile CLI ([details](phase-04-cli-offline-acceptance-and-handoff.md#task-10-expose-compile-cli)) (depends on 6, 9)
- [x] Task 11: Prove offline rich refactoring ([details](phase-04-cli-offline-acceptance-and-handoff.md#task-11-prove-offline-rich-refactoring)) (depends on 10)
- [x] Task 12: Document reviewer handoff ([details](phase-04-cli-offline-acceptance-and-handoff.md#task-12-document-reviewer-handoff)) (depends on 11)

## Commit Plan

- **Commit 1** (Tasks 1–3): `feat: freeze compiler inputs and persist resumable checkpoints`
- **Commit 2** (Tasks 4–6): `feat: plan grounded knowledge integration with optional inference`
- **Commit 3** (Tasks 7–9): `feat: stage rich article drafts with verified lineage`
- **Commit 4** (Tasks 10–12): `feat: expose and qualify the offline compilation workflow`

During eventual implementation use local `main` commits after tests, Ruff and strict mypy pass. The planning invocation creates only this bundle.

## Offline Demonstration

After implementation, `PATH="$PWD/.venv/bin:$PATH" bash ci/check-v1-05.sh` builds a scratch Git vault from synthetic RU/EN fixtures and builds the v1-04 index. It previews and stages an overview with linked concept/reference notes, checks protected bytes and lineage through `compile show --report --json` and `compile show --note UUID --json`, then resumes and compares UUIDs and proposal digest. Vault hashes and Git status must match before and after; no inference service or credential is needed.

## Definition of Done

- Task 1 confirms checked-in predecessor contracts and gates; no previous parser/provenance/index implementation duplicated.
- Offline CLI produces evidence-backed actions with coherent Obsidian Markdown, stable or newly allocated UUIDv4, resolved or explicitly pending targets, original hashes and complete coverage with measurable protected bytes; gaps block actionable drafts.
- Repeat and incremental tests prove no duplicate notes and bounded recomputation; failure, race, tamper and cancellation cannot publish incomplete or stale work as current.
- Fake provider and authorized adapter contract tests work offline; default invocation has no network effect. Canonical note/asset hashes and Git state remain unchanged.
- Required tests, Ruff, strict mypy and docs checkpoint pass. Qualified release evidence is separately recorded. v1-06 receives an immutable draft and exact human review/revalidation contract; v1-05 has no apply or approval route.
