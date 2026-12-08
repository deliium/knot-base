# Phase 3: Incremental HHKR

Plan: [index.md](index.md)  
Tasks: 7–9  
Depends on: Phase 2 / Task 6.

## Objective

Refresh affected postings after reviewed apply or human Git update, preserve grounded retrieval parity with a clean build, and make stale state actionable.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/cli.py` | Build at ~1641, search at ~1806 | Both currently reconstruct a pinned live view; builds already incrementally update SQLite. |
| `src/knot_base/adapters/retrieval_fts.py` | Generation revalidation, per-note transaction, sibling rebuild; feed `rowid` tie-break and size post-check | Fix parity and failed publication behavior within the existing index owner. |
| `src/knot_base/application/{knowledge_snapshot,retrieval_snapshot,retrieval_queries,context_builder}.py` | Live inventory and evidence projection, generation digest, query/context assembly | Reuse the same frozen view; a note tree and cross-note graph remain disjoint. |
| `src/knot_base/runtime/{doctor,paths}.py`, `src/knot_base/application/structure.py` | FTS5 probe and XDG/vault guards; pathless parser artifact keys | Diagnose safely; do not promise incremental scans or publish portable IR. |
| `tests/integration/{test_retrieval_index,test_doctor}.py`, `ci/check-v1-04.sh` | Existing rebuild parity for unchanged snapshot, capability smoke | Extend with changed data and refused generation. |

## Files to Change

| Path | Action | Responsibility |
|---|---|---|
| `src/knot_base/adapters/retrieval_fts.py`, `domain/retrieval_index.py` | Modify | Stable ranking, safe local generation publication and refresh counters. |
| `src/knot_base/application/index_workflow.py` | Create | Shared build/refresh orchestration over current snapshot and guarded revalidation. |
| `src/knot_base/{bootstrap,cli}.py`, `runtime/{doctor,paths}.py`, `application/{retrieval_queries,context_builder}.py` | Modify | Index health and bounded provenance/context diagnostics. |
| `tests/integration/{test_retrieval_index,test_doctor,test_cli_workflow}.py`, `tests/architecture/test_retrieval_boundaries.py` | Modify | Parity, staleness, failure safety and capability isolation. |

## Task 7: Make incremental publication deterministic and atomic

### Intent
Keep a failed refresh from publishing an invalid generation; ensure incremental ranking matches clean logical rebuild.

### Implementation Steps
1. Write changed-note parity and hard-limit failure regressions. In `retrieval_fts.py`, replace `rowid` tie-break with documented logical identifiers before each feed `LIMIT` (note UUID, node ID, start/end, remaining stable unit discriminator). Keep current feed scoring and fusion keys; bump index version for altered ranking semantics so old reader state is explicitly stale.
2. Use existing shared-read/exclusive-writer locking and pinned private XDG checkout namespace. On a compatible prior DB, back it up into an exclusively created sibling, apply changed posting groups there, enforce `MAX_INDEX_UNITS` before committing the scratch transaction, then run the existing FTS integrity check and close the connection. Do not use `_delete_all` as error handling after a commit. Require safe absence of outstanding journal/WAL/SHM siblings for both live and scratch files before replacement; refuse with the appropriate recovery/unsafe status instead of unlinking an unverified live sidecar. Apply the same publication path to rebuild. Check final size, disk budget, and sync the staged file; revalidate the guarded vault snapshot immediately before replacement while still under the exclusive index lock. Atomically replace and fsync the parent. Before replacement every refusal preserves the old DB and generation; a parent fsync error after replacement reports a distinct durability-uncertain diagnostic, with no automatic rollback or success claim. Reopen and verify the generation after a successful sync. Clean only staging files owned by this attempt; never mistake an interrupted sibling for a readable index.
3. Protect SQLite filename/sidecar walks: reuse runtime isolation checks, reject unsafe/symlink/multi-link ancestors/files, use private owned per-app directories and verify same-device containment immediately before opening under lease. Never pass vault path as SQLite output. On missing or incompatible baseline rebuild from source explicitly; report reason and count, never silently reuse unsafe state.

### Required Interfaces and Contracts
`RefreshStatsV1`: changed/removed/reused note groups, scanned count, generations and reason; dependent asset/link/policy mutations invalidate affected rows via existing unit projection or trigger explicit rebuild when dependency fidelity cannot be proven. Unchanged fast path performs no posting writes and should require no database copy. Whole inventory may be verified/reparsed, and on changed generations backup costs O(local DB bytes); this is incremental postings, not a sublinear disk claim.

### Requirement Evidence
Original Request HHKR 1–4 and Additional acceptance; `docs/retrieval.md` index lifecycle. Test unchanged, tied incremental, deletion, rename, asset-only, relation-only and forced version bump against rebuild ground truth.

### Error Handling and Logging
`DEBUG` scanned/reused counters and timings; `WARN` `INDEX_STALE`, missing, budget, busy or unsafe root using existing codes where defined. Preserve old publication on input change, budget, interruption or pre-publish errors; no query or source bytes logged.

### Tests
Extend `tests/integration/test_retrieval_index.py` with equal BM25 ties after reinsertions, mutation immediately before publication, unit and byte limits (old file hash and generation unchanged), outstanding/unsafe sidecars, failure before replacement versus parent fsync failure after it, killed scratch builder, duplicate UUID/refusal, unsafe XDG and fresh rebuild equality. Keep deterministic test limits.

### Acceptance Criteria
Equivalent projected content produces equivalent ordered citations despite different physical generations; rejected pre-publication work leaves prior DB unchanged.

### Verification
`.venv/bin/python -m pytest -q tests/integration/test_retrieval_index.py`; `bash ci/check-v1-04.sh`.

## Task 8: Expose index health and bounded diagnostics

### Intent
Make the model-free path diagnosable without edits or silent fallback.

### Implementation Steps
1. Add read-only index status query using existing retrieval reader, schema and current live view. In `doctor`, when `--vault` is given, distinguish `missing`, `current`, `stale`, `corrupt`, `busy`, `unavailable`, `recovery_required`; attach next action (index refresh, explicit rebuild, resolve recovery, FTS5 prerequisites). Never create DBs or directories on doctor/read misses. Do not identify stale spans as evidence; record diagnostic count or unknown when not measured.
2. Extend requested JSON/text diagnostics, retaining existing fields: document/tree counts and schema, separate confirmed graph count/schema, index state/version, chosen L0/L1/abstention, requested vs used context ceiling/tokenizer estimate, source-block coverage counts from relevant structure/compiler reports, model availability and reason. Compute on the same verified view; use null with reason for not measured or not applicable. `doctor` reports capability without contacting or auto-discovering remote models; FTS5 failure is actionable and qualification assertion is nonzero.
3. Reuse `ContextBudget`, existing evidence priority and overlap deduplication; preserve exact spans only when generation and bytes are current. Confirm `--dense local` absent model is explicit unavailable, while automatic defaults stay lexical/graph; do not extend L2/L3 or add tokenizer/model dependencies.

### Required Interfaces and Contracts
Schema-versioned additive `diagnostics`; codes keep missing/stale separate from legitimate `NO_EVIDENCE` and budget abstention. Logs carry only flags/counts/version; structured user output may include requested citations but never credentials. Doctor is read-only and bounded by current guard limits.

### Requirement Evidence
Original Request HHKR 3–5; ADR 0006/0009; RULES. Test absent index, wrong generation, clean rebuilt index, missing capability, exact L0/L1 and emission of both configured ceiling and consumption.

### Error Handling and Logging
`DEBUG` statuses and levels, `WARN` if stale/unavailable/recovery; redact absolute paths, prompts, quotations and model config. Unsupported capability returns `UNAVAILABLE`, never fake results.

### Tests
`tests/integration/test_doctor.py`: empty XDG leaves filesystem unchanged, distinguish corrupt/stale/no-FTS5/current; `test_retrieval_index.py`: context, model and evidence output and false-span checks; `test_retrieval_boundaries.py`: no extra capabilities.

### Acceptance Criteria
Doctor directs safe recovery, and both L0/L1 explain what they used while refusing stale or unsupported evidence.

### Verification
`.venv/bin/python -m pytest -q tests/integration/test_doctor.py tests/integration/test_retrieval_index.py tests/architecture/test_retrieval_boundaries.py`.

## Task 9: Wire refresh into the offline workflow

### Intent
Expose explicit incremental refresh on the normal CLI and prove the post-apply and recreate-index experience.

### Implementation Steps
1. Extract only shared build/refresh orchestration from `cli.py` into new `application/index_workflow.py`; take existing assembled read interfaces and local index writer via `bootstrap.py`. Reuse current revalidation callback and safe root/XDG ordering. `index build [--rebuild]` preserves existing contract; `index refresh` uses validated prior generation or explicit initial/incompatible fallback with cause. Do not trigger reindex as a side effect of approval, search, Git probe or doctor.
2. Extend the Phase 2 synthetic fixture run: `vault parse --require-tree`, `index build`, L0 and L1 grounded search, `graph path` against a verified typed-graph fixture, then compile/review/apply and `index refresh`; assert untouched posting groups reused. Compare citations (UUID, hash and bytes/spans plus graph directions) with a full build in a fresh XDG environment while canonical tree hashes remain identical. Test changed heading hierarchy and changed image bytes explicitly.
3. Use additive status counters and record timing, database size, scan count and rewritten groups on small fixtures. Compare against bounds rather than timing thresholds; portable cache profiling remains Phase 4.

### Required Interfaces and Contracts
Frozen knowledge revision is based on observed inventory/bytes and paths, not Git commit alone; generation includes index/parser versions and evidence projection. Same HEAD changed bytes can be stale; new HEAD with identical projected content may keep retrieval current while drafts become stale.

### Requirement Evidence
Original Request HHKR 1/2 and Additional acceptance; v1-04 native baselines. Compare appropriate canonical/evidence projections; no comparison based only on exit codes.

### Error Handling and Logging
`INFO` build/refresh strategy and counters, `WARN` bounded code for fallback; if unsafe or recovery required, refuse refresh and preserve state.

### Tests
Extend `tests/integration/test_cli_workflow.py` for full build/refresh, no automatic writes during search, deleted derived-state equivalent output and confirmed graph query.

### Acceptance Criteria
Users can reindex explicitly after apply or pull; impacted groups alone change when compatible; fresh rebuild returns the same logical evidence and no stale structural spans.

### Verification
`.venv/bin/python -m pytest -q tests/integration/test_cli_workflow.py tests/integration/test_retrieval_index.py`; manual scratch demo `kb index refresh --vault "$VAULT" --json`.

## Phase Risks and Mitigations
- Index consistency is safety-relevant: test stale bytes, interrupted refresh and parity first. Keep protected structures and original evidence as v1-02/03/04 contracts; no new model or index backend, no package or license change. Bound peak scratch disk; report measured posting work honestly.
- Demo: paired L0/L1 query around an Atlas heading/asset edit; stale result refused, refreshed evidence matches fresh rebuild.

## Phase Completion Checklist
- Refresh/read-only health tests pass; no canonical writes or model dependency.
- Update manifest after verification.
