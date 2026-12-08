<!-- aif:plan-mode:ultra -->
# Ultra Implementation Plan: Human approvals, multi-file transactions and safe application

Mode: ultra  
Plan ID: `v1-06-changeset-approval-safety`  
Branch: `main`  
Created: 2026-12-08  
Status: **IMPLEMENTED — local gates green; release-only qualification remains operator-run**

## Original Request
v1-06-changeset-approval-safety

# Knot Base v1 / v1-06-changeset-approval-safety

Planning task: **Human approvals, multi-file transactions and safe application**.
Use the exact plan ID `v1-06-changeset-approval-safety`.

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
Requires foundation and typed proposal contracts (01), source and UUID migration proposals (02), schema (03) and compiler drafts (05). This is the ONLY module allowed to persist approved knowledge changes.

## Goal
Make knowledge writes safe, inspectable, intentionally authorized and recoverable across Obsidian edits and Git pulls. Implement practical approval CLI for v1 and reusable API contracts for eventual Obsidian-native review in v2.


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

1. Treat v1-02 source spans, derived structural node IDs and v1-05 transformation maps as **evidence for the review**, not as stable canonical identifiers that replace frontmatter note UUIDv4.
2. Bind approvals to exact canonical UUID/path, original content hash, relevant asset hashes, ChangeSet/schema/revision hash and proposed final outputs. A document edited after L1 retrieval or after proposal generation must be marked STALE before any write.
3. Validate coverage of every source block from the transformation map: tables, literal numeric values, image references, formulas, code, diagrams, citations, backlinks and sources. An unaccounted source element or dangling attachment is a blocking error unless explicitly acknowledged as intentional removal.
4. Multi-file operations should stage files, detect Git conflicts and symlink/path escape, serialize applications per vault, journal progress and support deterministic recovery after fault injection. POSIX multi-file rename is not atomic; do not claim it is.
5. Preserve identity across refactors: UUID of a continuing article remains unchanged; new notes get fresh UUIDv4; old aliases, headings/blocks, source references and links are migrated or flagged for review. Derived node IDs may remap without losing canonical note identity.
6. No component from retrieval, embeddings, PageIndex, Graphify, external LLM or compiler can bypass the trusted writer. The proposed ChangeSet is data, never executable instructions. Existing git history and an optional second cache repository cannot override authorization or current vault truth.
7. Ensure review CLI surfaces a structural preview (proposed overview and new note list), before/after diff, source-to-output block coverage, attachments, broken-links warnings and token/LLM-related metadata without exposing secrets.

## Additional acceptance checks

- Approval-bound hash mismatch, concurrent Git pull, duplicated UUID, changed attachment and injected source instruction each block application before touching canonical user files.
- Fault-injected interruption during a multi-file restructure is recoverable with no silent source loss; show the exact recovery journal/state transitions.

## Required scope
1. Define a versioned `ChangeSet` with immutable ID, exact source/baseline hashes, vault identity, canonical UUID targets, ordered operations `CREATE|EDIT|MOVE|ARCHIVE|DELETE|RELINK|ATTACH`, expected before/after document structures, attachment hashes, provenance, risks, and audit states (`DRAFT|VALIDATED|PENDING|APPROVED|APPLYING|APPLIED|REJECTED|STALE|FAILED|ROLLED_BACK`).
2. Provide a human-review flow `kb proposals list|show|diff|approve|reject|apply` with a per-operation summary, readability-preserving Markdown unified diff, rendered-info/asset inventory, original->new block coverage and controls to reject subsets or an entire bundle, with revalidation after edits.
3. Enforce a **real authorization boundary**: no LLM/provider/analysis/parser/indexer can write to canonical vault; only trusted apply module writes approved, scoped operations after comparing UUID+content hashes and verifying approval tied to a specific exact proposal revision.
4. Validate IDs, links, image embeds, asset existence, YAML schema, rich table/formula/code preservation, path canonicalization, case collision, symlink escape, sensitive data rules, link relocation and archival strategy before committing.
5. Implement safe multi-file apply: preflight and recheck, stage outputs under private runtime, journal operations, fsync/atomic rename where feasible, serialized per-vault writer, durable recovery or compensating rollback after partial failure, with explicit limitations of POSIX multi-file atomicity.
6. Integrate **Git safely**: inspect modified/untracked/conflicted state, capture a checkpoint/manifest without resetting/cleaning unrelated files, detect changes from Git pull and parallel devices, never auto-push, never create a branch; work on main only. Git history is complementary to rollback journal and does not equal atomic transactions.
7. Support UUIDv4 migration approval and preservation across restructuring. Batch approvals allowed only with a manifest listing every target file and a summary of high-risk changes; destructive removal requires explicit separate acknowledgement.
8. Ensure rejected relations/merges can become persistent policy/decision records in canonical vault only after approval; local queue itself never Git-synced. Prevent replaying an approval token for new content.
9. Implement fault injection scenarios (crash after file N, disk full, changed file, missing attachment, malformed source, concurrent index refresh, Git conflict, stale approval, malicious path, interrupted process).
10. Produce audit logs excluding secrets and sensitive excerpts by default, with stable operation IDs, but preserve human-readable reasons and exact error context in local secure storage.

## Out of scope
Cloud collaboration server, CRDT editing, auto-approval of model changes, external browser editor, Git reset of user work, unsafe blanket write permissions.

## Acceptance criteria
- Hash mismatch prevents writes and requests regeneration; approval is not reusable after source/proposal change.
- A known crash at every specified phase leaves the vault either intact or fully recoverable with no silently lost user file or attachment.
- No unapproved operation or unsafe path can change canonical knowledge; property/fuzz tests cover malicious input.
- Old notes and links are migrated with UUID continuity and full rich-content coverage; auditable diff can be reviewed before approval.
- Git main-only flow passes tests with clean, dirty and conflicting vaults without creating branches or pushing.

## Settings

- Testing: yes — unit, deterministic property/fuzz, architecture, subprocess fault injection, real Git and offline integration.
- Logging: verbose — redacted structured stderr; private local audit for reasons/context.
- Docs: yes — mandatory `/aif-docs` checkpoint.
- Methodology: TDD for authorization, validation, filesystem, coordination and recovery; deterministic behavior and explicit tests elsewhere.
- Git: enabled; existing `main` only. Eventual incremental local commits; no AI authorship trailers, branch/worktree/PR creation or automatic push. Plan format: `slug`.
- Language: English UI/artifacts, technical terms retained.
- The quoted marker in the Original Request is HTML-escaped for display so the manifest contains exactly one literal machine marker.

## Roadmap Linkage

Milestone: "v1-06 — Review, apply and recovery"  
Rationale: The current roadmap and v1-05 handoff assign this plan to v1-06; the milestone remains unchecked while P5 blocks implementation.

## Preflight Gates and Dependencies

Inspected `main` at `aa01fbf`; no production approval/apply/recover path exists. Foundation approval tests exercise a fake verifier and applier, while the compiler only stages immutable local data.

| Gate | Observed contracts and evidence | Status |
|---|---|---|
| P1 — [v1-01 foundation](../v1-01-project-foundation-architecture/index.md) | The named [retrofit](../../../docs/v1-01-existing-plan-and-implementation-retrofit.md) exists and records a local conditional pass. Verified actual `NoteId`, `StructuralNodeId`, `SourceSpan`, `DocumentTree`, `IndexFingerprint`, changes/permit ports, `application/workflow.py`, `runtime/safe_read.py`, and disjoint bundles and tests. Foundation does not ship a real writer or recovery. | Local PASS for consumed contracts |
| P2 — [v1-02 ingestion](../v1-02-vault-source-ingestion/index.md) | [Handoff](../../../docs/v1-02-v1-03-handoff.md), real parser/tree, source manifests and stores, link/asset reports and inert `IdentityDraftSet` via `application/identity_plan.py`. Current migration draft is not approved. | Local PASS for Markdown and supported staged bytes; PDF/DOCX and coarse lineage outside baseline |
| P3 — [v1-03 schema and provenance](../v1-03-knowledge-model-provenance/index.md) | [Handoff](../../../docs/v1-03-v1-04-handoff.md), `load_knowledge_snapshot`, strict knowledge codecs and provenance checks, confirmed-only graph. This plan consumes validation; it does not reinterpret statuses or add graph traversal. | Local PASS |
| P4 — [v1-04 retrieval](../v1-04-hybrid-knowledge-retrieval/index.md) | `build_retrieval_snapshot`, FTS generation, cited L0/L1 and budgeted context. Use independently recomputed vault revision and generation; derived index state confers no authority. | Local PASS for consumed vectorless slice; optional inference/runtime qualification out of scope |
| P5 — [v1-05 compiler](../v1-05-knowledge-compilation-refactoring/index.md) | Local compiler completion and remediation are recorded; active producer and [handoff](../../../docs/v1-05-v1-06-handoff.md) exist. `stage_compilation` and `load_compiler_draft` verify some integrity fields; the review-specific contract still differs from handoff. | **BLOCKED for apply intake**; see below |
| Qualified release | Operator wheelhouse, artifacts/install/SBOM and installed CI inside a network namespace. | **NOT RUN**; release-only for otherwise locally verified contracts |

Fresh planning evidence at `aa01fbf`: **685 tests passed, 2 qualification-only skips**; Ruff lint/format passed (201 files formatting check); strict mypy passed (87 files); `ci/check-v1-02.sh` through `ci/check-v1-05.sh` all passed offline; `kb doctor --json` reports FTS5 `ok`. These checks neither close milestones nor prove an authoritative approval handoff.

The v1-05 remediation adds exact `evidence_mappings` to producer output. A follow-up on the observed remediation working tree passed **700 tests with 2 qualification-only skips**, Ruff lint/format (204 files formatting check), strict mypy and the v1-05 offline demonstration. Refinement rechecked the producer and roadmap at `3dcfc36`, after compiler fixes `2131bc8`; the draft generation value, manifest contents and selected head-entry checks still show the P5 gaps below. Task 1 must rerun the gates at the eventual implementation revision.

### Blocking Open Questions

- **P5 producer remediation is required before implementation.** `src/knot_base/application/compiler_draft.py` sets `DraftEnvelope.retrieval_generation` to `snapshot.revision`, whereas v1-04 derives a separate retrieval generation. Its `_manifest` only contains note-role/hash pairs; `COMPILER_REVIEW_MANIFEST` currently binds the coverage report hash. That does not supply immutable selected input/mode, separate generation, asset expectations, link migrations, retention and decision details claimed in the handoff. `load_compiler_draft` verifies decoded version/ChangeSet internally and report/operation blobs, but does not compare selected head digest/report to the envelope or cross-check the report issue's binding. Also, its native ChangeSet revision (`1`) differs from an independently allocated envelope version, while the v1 fake apply flow requires the numbers to match. These are code-level findings, not test-run failures. Task 1 gives the explicit producer acceptance contract, including version >1 and artifact tamper tests; v1-06 does not retrofit the compiler or infer missing values. Prior compiler drafts stay inspectable and need regeneration for approval.
- **External-writer coordination is a condition of the design.** Require pausing Obsidian/Git/sync during the short apply/recovery window. The before-write Git-pull test proves observed changes block before mutation; mid-transaction interference stops or enters recovery without replacing unrecognized objects. Guaranteeing *every possible* arbitrary Git pull or editor write blocks before the first syscall would need an external exclusion mechanism those programs honor. The plan does not claim that guarantee for uncoordinated processes. If it is required across raw external writers, that is an additional deployment/design gate.

## Requirements Reconciliation

Authority: the Original Request, current `.ai-factory/ROADMAP.md` and shipped v1-05→v1-06 handoff agree on ownership; accepted ADRs and `.ai-factory/RULES.md` govern invariants. The v1-01 retrofit and ADR 0003 retain older milestone labels; use their verified contracts and safety rules with the current v1-06 numbering. For already admitted official SQLite/FTS5, ADR 0009 supersedes historical `NOT_ADOPTED`; no new dependency or runtime is admitted here. The request's `DELETE` is removal from the working knowledge path with a verified retained original, in agreement with ADR 0003's no-permanent-delete rule.

| Decision / supported combination | Source and material behavior | Verification evidence |
|---|---|---|
| R1 — Predecessor complete/incomplete | Original Request preflight, v1-01 retrofit and v1-05 handoff: qualified gates are distinct; incomplete producer handoff disables approval implementation. | Task 1 verifies regenerated producer artifacts and full local history. |
| R2 — Current compiler draft vs legacy/stale | HHKR 1–2/6–7, v1-05 draft handoff. Current complete draft becomes DRAFT; legacy is historical, drift is STALE, malformed/tampered is refused without effects. | Real Atlas note and staged Markdown; attachment/hash/pointer change and historical inspection. |
| R3 — Source coverage, omission, preservation | HHKR 2–5 and required scope 1/4/7, ADR 0003. Recompute exact hashes/coverage; documented intentional omissions need per-element acknowledgement and retained originals; non-overridable blocked/missing coverage, dangling attachments and malformed YAML cannot apply. | Tables, numbers, diagrams, code, formulas, embeds, citations, backlinks, omissions and rich CRLF/UTF-8 tests. |
| R4 — Subsets or whole rejection | Required scope 2/8; immutability in `domain/changes.py`. Entire rejection stays REJECTED; a successful subset transition atomically rejects the parent and selects a distinct revalidated child with no inherited approval. | Reject linked/UUID-breaking subsets; fail an in-flight approval/apply if the selected revision changes during its prompt. |
| R5 — Clean, dirty or conflicted Git | Required scope 5–6, `.ai-factory/RULES.md`, threat model T8/T19. Clean and safe bounded dirty states can prepare; active/conflicted/drifting states block before mutation if observed at preflight. | Real local repositories, stale checkout after pull, unchanged index/refs, no Git writes/network. |
| R6 — Continue, create, relocate or migrate identity | HHKR 1/5, UUID migration scope and ADR 0002. Preserve continuing/moved UUID, assign fresh to new notes, cover every legacy duplicate member and exact preimage. | Cross-note UUID continuity, raw legacy-ID splice, duplicate/alias/anchor checks. |
| R7 — Destructive or metadata effect | Required scope 4/7/8, ADR 0003 and v1-03 codec. Separate acknowledgement and retained immutable originals; rejection reason local until a distinctly approved typed canonical decision. | Verify no purge, delete without retention blocks, independent decision proposal. |
| R8 — Missing, fresh, mismatched or replayed authority | Required scope 2–3/7–8, ADR 0003. Exact fresh in-process single claim; persistent intent alone insufficient; verified receipt may replay read-only. | PTY, stale/replayed token and failing last-moment validation tests. |
| R9 — Explicit display vs telemetry | HHKR 7, required scope 10 and `.ai-factory/RULES.md`. Inert review can show exact data explicitly; stderr has codes/opaque IDs; reasons and typed error context live in secure local audit. | Terminal controls, secret/canary and structured JSON tests. |
| R10 — Prepare, interrupted, committed, foreign recovery | HHKR 4/6 and required scope 5/9, ADR 0003. No user-file writes on prepare failure; restore known preimages or explicitly finalize an independently verified committed receipt. A visible record after failed sync does not prove durability. | Per-barrier crashes, disk full, uncertain commit sync, interrupted rollback and finalization, exact journal trace. |
| R11 — Cooperative concurrency and inert sources | HHKR 6, required scope 3/9, threat model T2/T5/T7/T25. Only trusted apply mutates; a shared lease excludes index refresh while writing; copied source words never authorize, injected action fields block. | Negative capability tests, real-process index/transaction contention, hostile input refusal. |

## Architecture and Decisions

- **Data path:** immutable origin and blobs → v2 review ChangeSet with typed effects → guarded live and virtual-after validation → exact review/intent → fresh trusted terminal permit → sole `ChangeApplier` → durable PREPARED/step/COMMITTED records → receipt or exact compensating recovery.
- Keep v1 ChangeSet bytes compatible, map only known typed operations, and extend authority additively. Canonical UUIDs own identity; derived IDs/spans/context budgets support review. Application services use read/validation ports; only bootstrap connects production apply and recovery.
- Preserve vault contents and original material through checked archives/copies. Git is a read-only witness; no Git index or refs mutation, automatic commits, or reliance on Git to recover. XDG stores proposals, audit, verified copies and journal; private same-mount reserved scratch is temporary, excluded from KB inventory, and signals outstanding recovery across XDG roots.
- Linux-only qualification covers guarded relative operations, `flock`, `fsync` and non-clobber rename. Non-cooperating apps may observe intermediate state. One live scan per validation, one final coherent recheck, and bounded manifest/byte budgets; no repeated analysis/model calls.

## In Scope

- Versioned review ChangeSet and validation; review/list/show/diff/approve/reject/subsets; UUID migration, archive, scoped removals, relink, attach and typed decision/policy publication; exact local approval, recoverable multi-file writes, Git preflight, audit and offline CLI/tests/docs.

## Out of Scope

- Cloud collaboration, CRDTs, auto-approval, external editor, GUI/plugin/ACP/MCP implementation, Git reset/clean/sync/remotes and pushed history, same-UID hostile code isolation, unqualified mounts or permanent destruction of original material; new parsers, graph/retrieval algorithms, models, hosted services or third-party dependencies.

## Risks

- Incomplete predecessor metadata can hide altered evidence: fail the P5 gate and require a fresh, jointly bound producer artifact.
- External changes and power loss can produce mixed observations: use non-clobber operations, durable intents/preimages, quiescent external tools and explicit reconciliation; never claim POSIX multi-file atomicity.
- Crash cleanup or storage exhaustion may require retained local evidence: never prune active transaction data; recover from a proven journal or preserve what remains and stop.
- Byte fidelity is mechanically testable; editorial or semantic fidelity remains a human decision. First-party `CC0-1.0` public-release licensing remains unresolved.

## Phase Index

1. [Phase 1: Contracts and intake](phase-01-contracts-and-intake.md) — Tasks 1–3
2. [Phase 2: Validation and authorization](phase-02-validation-and-authorization.md) — Tasks 4–6
3. [Phase 3: CLI preflight and journal](phase-03-cli-preflight-and-journal.md) — Tasks 7–9
4. [Phase 4: Apply, recovery and qualification](phase-04-apply-recovery-and-qualification.md) — Tasks 10–12

## Cross-Phase Dependencies

- Task 1 gates all feature work; Tasks 2–3 establish immutable effects consumed by Tasks 4–6.
- Task 7 implements the CLI with injected test ports; production `stage`/`approve`/`reject`/`apply` and mutating recovery stay disabled. Task 8 implements the concrete Git/lease ports used by Tasks 4 and 6; Task 9 prepares authorized effects under that lease.
- Task 10 combines validation, authority and preparation; Task 11 depends on Tasks 7, 8 and 10 to enable stateful commands and the shared-reader guard together. Task 12 demonstrates and documents that complete path.

## Tasks

### Phase 1: Contracts and intake
- [x] Task 1: Verify predecessor gates ([details](phase-01-contracts-and-intake.md#task-1-verify-predecessor-gates))
- [x] Task 2: Define the versioned review ChangeSet ([details](phase-01-contracts-and-intake.md#task-2-define-the-versioned-review-changeset)) (depends on 1)
- [x] Task 3: Import immutable predecessor drafts ([details](phase-01-contracts-and-intake.md#task-3-import-immutable-predecessor-drafts)) (depends on 2)

### Phase 2: Validation and authorization
- [x] Task 4: Validate the live vault and projected result ([details](phase-02-validation-and-authorization.md#task-4-validate-the-live-vault-and-projected-result)) (depends on 3)
- [x] Task 5: Render the exact review and allow explicit subsets ([details](phase-02-validation-and-authorization.md#task-5-render-the-exact-review-and-allow-explicit-subsets)) (depends on 4)
- [x] Task 6: Isolate human authority and audit transitions ([details](phase-02-validation-and-authorization.md#task-6-isolate-human-authority-and-audit-transitions)) (depends on 4, 5)

### Phase 3: CLI preflight and journal
- [x] Task 7: Expose the review CLI ([details](phase-03-cli-preflight-and-journal.md#task-7-expose-the-review-cli)) (depends on 5, 6)
- [x] Task 8: Coordinate Git preflight and vault access ([details](phase-03-cli-preflight-and-journal.md#task-8-coordinate-git-preflight-and-vault-access)) (depends on 4, 6)
- [x] Task 9: Implement durable preparation ([details](phase-03-cli-preflight-and-journal.md#task-9-implement-durable-preparation)) (depends on 6, 8)

### Phase 4: Apply, recovery and qualification
- [x] Task 10: Apply and recover exact effects ([details](phase-04-apply-recovery-and-qualification.md#task-10-apply-and-recover-exact-effects)) (depends on 4, 6, 8, 9)
- [x] Task 11: Wire contracts and enforce capability isolation ([details](phase-04-apply-recovery-and-qualification.md#task-11-wire-contracts-and-enforce-capability-isolation)) (depends on 7, 8, 10)
- [x] Task 12: Deliver the offline demonstration and recovery guide ([details](phase-04-apply-recovery-and-qualification.md#task-12-deliver-the-offline-demonstration-and-recovery-guide)) (depends on 11)

## Commit Plan

- **Commit 1** (Tasks 1–3): `feat: define reviewed changes and verify draft intake`
- **Commit 2** (Tasks 4–6): `feat: validate change effects and bind human review intent`
- **Commit 3** (Tasks 7–9): `feat: expose proposals and prepare vault transactions safely`
- **Commit 4** (Tasks 10–12): `feat: apply and recover approved vault transactions offline`

Only eventual local implementation commits on `main` after their gates.

## Offline Demonstration

After implementation, `PATH="$PWD/.venv/bin:$PATH" bash ci/check-v1-06.sh` uses an isolated local `main` vault copied from `tests/fixtures/compiler-vault`. Use `kb index build` and `kb compile stage` for Atlas (`aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa`), then `kb proposals stage`, `show`, `diff`, `approve` and `apply` for the returned review ID/version/digest. Compare before/after UUIDs, tables, formulas, code, diagram, backlinks, attachment hashes and originals; reapply only to read the verified receipt. The CLI demo includes attachment-drift refusal. The separate Linux subprocess suite in `tests/integration/test_apply_recovery.py` injects interruption after a journaled rename, checks public recovery status and exact rollback, and separately verifies a committed transaction through `--finalize`. A local-origin Git-pull test exercises pre-write drift. No credentials, model or real vault required.

## Definition of Done

- Task 1 clears the P5 handoff blocker with code and test evidence; release-only gates are separately reported. No predecessor pipeline is duplicated.
- Human review displays full effects, structural changes, omissions and source/asset hashes. The verified scope, exact revision and fresh single-claim confirmation are mandatory. Rejected and stale revisions cannot mutate the vault.
- One writer and restricted recovery enforce UUID continuity, exact original retention, virtual-after validation and fail-closed filesystem/Git handling. Per-barrier fault tests prove no silent data loss and audited transitions.
- Git clean, safe dirty, conflict and real drift paths; offline rich fixture, deterministic property, architecture, integration, docs, Ruff and strict mypy pass, with no source leakage or network. Qualified wheelhouse, installed network isolation and first-party release licensing are explicitly accounted for.
