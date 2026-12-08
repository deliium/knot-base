# Phase 4: Apply, recovery and qualification

Plan: [index.md](index.md)  
Tasks: 10–12  
Depends on: Phase 3 / Tasks 7–9, including concrete Git/lease coordination for production activation

## Objective

Enable the single authorized writer, prove it reconciles interrupted multi-file changes without losing originals or overwriting unrelated content, and qualify the offline CLI.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/application/workflow.py`, `src/knot_base/ports.py` | `apply_reviewed` v1, `ChangeApplier` | Existing fake contract; production v2 wiring is new |
| `tests/architecture/test_write_boundary.py`, `test_derived_write_boundary.py`, `test_retrieval_boundaries.py` | AST writer/permit/import checks | Tight allowlist must account for the real writer and continue rejecting bypasses |
| `src/knot_base/adapters/retrieval_fts.py`, `src/knot_base/cli.py` | Current generation publication and CLI orchestration | Add reader coordination at edges, not inside retrieval providers |
| `docs/adr/0003-approval-and-recovery.md`, `docs/threat-model.md` | Original retention, exact compensation, advisory limit | Recovery is not Git rollback or a re-execution of the proposal |
| `ci/check-v1-05.sh`, `tests/fixtures/compiler-vault/atlas.md`, `ci/check-linux.sh` | Scratch vault and installed/offline conventions | Reuse a real predecessor artifact and verify local/qualified gates distinctly |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/adapters/change_applier.py` | Create | Sole authorized executor and exact compensating recovery |
| `src/knot_base/adapters/apply_journal.py`, `src/knot_base/runtime/transaction_fs.py` | Modify | Step observation/reconciliation and receipt finalization |
| `src/knot_base/bootstrap.py`, `src/knot_base/cli.py`, `src/knot_base/runtime/vault_coordination.py` | Modify | Opt-in activation, read barrier, trusted apply/recover wiring |
| `tests/integration/test_apply_recovery.py`, `test_v1_06_acceptance.py`, `tests/property/test_apply_recovery.py` | Create | Fault matrix, real-process and local Git/CLI checks |
| `tests/architecture/test_write_boundary.py`, `test_retrieval_boundaries.py`, `test_derived_write_boundary.py` | Modify | Allow only the writer/issuer entry points and add negative checks |
| `ci/check-v1-06.sh`, `docs/approval-and-recovery.md` | Create | Offline demonstration, user/recovery guide |
| `README.md`, `docs/architecture.md`, `docs/development.md`, `docs/threat-model.md`, `docs/vault-format.md`, `docs/dependencies.md` | Modify | Command links, decisions, scratch/namespace and platform constraints, gates |

## Task 10: Apply and recover exact effects

### Intent

Make every user-file effect authorized, durable and explainable even after abnormal termination.

### Implementation Steps

1. Implement `VaultChangeApplier.apply_reviewed(change, permit)` under the exclusive pinned lease. Refuse a foreign, consumed or mismatched permit; revalidate checkout, live hashes/UUIDs and expected absences, policy, Git and all postimages, then consume the grant once and prepare. Recheck root, selected parents and bytes plus the full strict Git observation after preparation and before the first user-file effect; use the targeted checks of Task 8 between effects and a final coherent observation before `COMMITTED`. If no user-file/directory effect could have happened, durably record `ABORTED_NO_EFFECT` before projecting `STALE` or `FAILED` and cleaning verified private data. Once a user-file effect may have happened, leave evidence for recovery. No automatic retry.
2. Expand declared effects in deterministic order. Install pre-staged missing directories shallowest first, with recorded inode and no clobber. Publish creates/attachments/originals with no-replace rename from known scratch after `STEP_INTENT`. For `EDIT`, `RELINK` and metadata replacement, move exact current file to unique private quarantine (same-mount no-replace), re-read the captured inode/hash, then publish reviewed postimage by no-replace; use two durable intents. `MOVE`/`ARCHIVE` publish an independently verified byte-identical destination before quarantining the source; `DELETE` quarantines only after checking the approved immutable original already exists in the vault or was published by an earlier approved op. Edits can temporarily leave a path absent. If a path changes between observation and quarantine, do not install over it: preserve the captured actual object and require review/compensation. Never unlink a live name just because its hash once matched.
3. For each substep durably record `STEP_INTENT`, execute a single non-clobber filesystem primitive, fsync affected directories (and file where required), then durably record `STEP_DONE`. Stop if durability is uncertain and use the journal rules in Task 9 rather than issuing another effect. After all effects verify postimages, stable identities and resulting vault revision; fsync relevant data, then publish and sync `COMMITTED` with the exact final revision and receipt. Only durable `COMMITTED` is a commit. Project it to the queue `APPLIED` before cleaning verified private scratch. No automatic Git add/commit or index rebuild.
4. Define a strict recovery dispatch table. `--status` only observes (including `durability-uncertain`); it does not append events or clean up. With no commit record, `--rollback` requires proof of durable forward intents and known bytes/identities, a current observation and interactive confirmation; then compensate proved substeps in reverse order with durable rollback intents, no-replace restore/quarantine, sync and rechecks. If an apparent commit record survived a failed sync, do not roll back or report success from readback: `--finalize` may make the exact record durable only after verifying the full journal and the expected final state. Any malformed, foreign or unverifiable state, or active external Git writer, returns `RECOVERY_REQUIRED` and retains evidence. Recovery never uses Git to reconstruct missing preimages.
5. For a verified durable `COMMITTED`, `ROLLED_BACK`, or `ABORTED_NO_EFFECT` journal, `--finalize` reconciles the local projection (`APPLIED`, `ROLLED_BACK`, or the recorded no-effect state) and resumes deletion of verified private scratch only. It does not re-execute, compensate or change reviewed paths. `--rollback` refuses committed/finished transactions and never finalizes one. Show the exact recovery action before confirmation, then reacquire the exclusive lease and compare the journal tail and observations before proceeding. Preserve the terminal record, receipts and retained originals; keep the marker until cleanup of transaction-owned children is proven. An interrupted marker/directory removal is recoverable only with the matching durable terminal record and known scratch identity; unknown entries block, including with a different XDG root. A reversal after commit requires a fresh reviewed ChangeSet.

### Required Interfaces and Contracts

- `apply_reviewed` returns `ApplyReceipt` only after durable commit, or fail-closed `Result`; receipt lookup is read-only and requires the expected final revision/hash plus exact checkout and version. `recover` uses only verified local journal authority for restricted compensation/finalization; no new proposal input, no bypass mutation mode.
- Canonical files must survive all known crash cut points. History example: `PREPARING → PREPARED → STEP_INTENT(1, install) → STEP_DONE(1) → STEP_INTENT(2, quarantine) → [crash after rename]`; recovery observes the known moved preimage, writes `ROLLBACK_INTENT(2) → ROLLBACK_DONE(2) → ROLLBACK_INTENT(1) → ROLLBACK_DONE(1) → ROLLED_BACK`. A crash after `COMMITTED` verifies and concludes `APPLIED`; it does not roll back. The current HEAD, original/asset hashes and every path outside effects remain untouched.
- Bound complexity to one full content preflight and one full final content verification per apply, plus the barrier Git observations and targeted checks in Task 8. Staging is bounded by affected bytes and manifest size. Recovery scans touched paths and journal steps, not Git history.

### Requirement Evidence

Original Request HHKR 2–6, required scope 3–10 and crash acceptance; ADR 0003, threat model T2/T3/T6/T8/T14; R3/R5–R8/R10.

### Error Handling and Logging

DEBUG `transaction_id`, stable `op_id`, durable step/sequence, typed status; INFO commit/rollback/verified replay; WARN `RECOVERY_REQUIRED`, `STALE_REVISION`, `IO_FAILURE` or `DESTINATION_CONFLICT` and fixed recovery hint. Full diagnostic context is private. No automatic repair of external changes or sensitive content in logs.

### Tests

TDD parametrized subprocess kills before and after each intent, rename, fsync, progress, commit, queue projection, cleanup and each rollback barrier; verify byte tree and directory manifests, journal sequence, retained XDG preimages, immutable canonical originals, property-repeated recovery and no second mutation. Test distinct cases: interrupted rollback resumes rollback, durable commit with interrupted cleanup resumes only finalization, and a readable commit with failed directory sync is neither applied nor rollback-eligible until resolved. Assert `--status` changes no journal or canonical bytes. Inject disk full, crash after file N, source edits, missing attachments, malformed metadata, duplicate UUID, altered staged bytes, interfering Git pull, index refresh and foreign/missing state. Use only injected test faults in `tests/integration/test_apply_recovery.py`; fresh recovery runs use the production command and no fault interface.

### Acceptance Criteria

Unmatched approval and pre-mutation drift cannot touch user files. Every scheduled interruption yields intact files or provably exact restoration/finalization; foreign bytes are never overwritten or silently discarded. Receipt-only replay has no canonical effects.

### Verification

`.venv/bin/python -m pytest -q tests/integration/test_apply_recovery.py tests/property/test_apply_recovery.py`; expect each journal barrier/compensation and foreign-file stop to pass on Linux.

## Task 11: Wire contracts and enforce capability isolation

### Intent

Activate only the reviewed CLI/API path and make bypasses structurally difficult and test-visible.

### Implementation Steps

1. Wire `compose_review`/`compose_apply` additions in `bootstrap.py` to concrete private state, TTY broker, verifier and writer. Task 8's concrete coordination must be available before enabling `stage`, `approve`, `reject`, `apply` or mutating recovery. Only the apply bundle receives applier/verifier; CLI `proposals apply`, `apply` and `recover` call typed application workflows. Do not instantiate writer/approval functions for compile/analysis, retrieval, cache, source import, parser or graph operations.
2. Gate vault-backed review, vault/knowledge/compiler/retrieval reads and index publication at entry-point orchestration with a shared pinned root lease and recovery-marker check. Pass a read-only session borrowing that descriptor for validation and scans, never pass writer descriptors/capabilities inward. Ensure `index build` holds the shared lease through generation publish; acquire before FTS locks. No provider-specific or HHKR index algorithms added. Stale generations remain rebuildable; pending or interrupted writes block refresh/read publication that could appear current. Help, version and read-only local history that do not inspect current vault contents do not claim a live observation.
3. Extend AST allowlists narrowly for explicit sole-writer helpers, local-only journal/store and one trusted `_issue` site. Assert no forbidden raw mutation entry points, indirect access through bootstrap/protocol imports or dynamic execution from untrusted inputs; allow only the explicitly fixed native ABI wrapper in the transaction filesystem module. Check byte invariance for all analysis/compile/index routes on the fixture. Run all release/CI qualification only with provisioned offline artifacts.

### Required Interfaces and Contracts

- Runtime apply/recovery calls carry a verified `ReviewedChangeSet` or owned transaction ID only. Shared read guard communicates status, never mutation authority. `TDD` covers real filesystem before enabling command links.

### Requirement Evidence

Original Request HHKR 6, required scope 2–3/5/9, ADR 0003 and `tests/architecture/test_write_boundary.py`; R2/R8/R10/R11.

### Error Handling and Logging

On blocked root/marker emit `BUSY` or `RECOVERY_REQUIRED`; no automatic index/cache refresh. DEBUG composition route and INFO public success only; no descriptor/path/vault data in logs.

### Tests

Negative AST fixtures for forged mint, raw writes, dependency on a private writer module and indirect provider import. Real concurrent refresh and writer/recovery across isolated XDG processes. Invoke the actual CLI for valid apply, refusal, status/rollback, clean and dirty Git, real conflict and offline pull, over the actual synthetic Atlas compiler route.

### Acceptance Criteria

Only trusted reviewed apply/recovery mutates canonical files, known pending transactions cannot publish a fresh index, and old ingest/knowledge/retrieval usage works on unchanged data.

### Verification

`.venv/bin/python -m pytest -q tests/architecture tests/integration/test_v1_06_acceptance.py tests/integration/test_retrieval_index.py`; expect preserved old entry points and isolated new capability.

## Task 12: Deliver the offline demonstration and recovery guide

### Intent

Give users a reproducible review/apply/rollback example and exact limits, with release gates independently auditable.

### Implementation Steps

1. Implement `ci/check-v1-06.sh` using scratch `HOME` and XDG roots, `git init -b main`, the Atlas fixture copy and deterministic PTY automation limited to synthetic approval. Do not mutate real vaults or invoke a remote; stage a real compiler draft, inspect structure, diff, coverage and asset proof, show stale refusal in a separate fixture, then apply the healthy transaction and verify receipt replay, UUID continuity and protected bytes. Run the crash transcript separately through `tests/integration/test_apply_recovery.py`; inject a fault at the trusted subprocess test seam, then invoke the ordinary `kb recover` routing against that scratch vault. The production CLI and the shell demo contain no crash switch. Keep credentials/model weights absent.
2. Route the mandatory docs checkpoint through `/aif-docs`. Document exact CLI modes (including read-only `--status`, compensation via `--rollback`, and private cleanup via `--finalize`), quoted output and trust, risks and acknowledgement, stable IDs vs derived spans, no permanent deletion, Git/Obsidian quiescence, local XDG privacy/backup retention, reserved scratch, known crash examples and operator reconciliation instructions. Correct ownership references only in affected product docs; leave `.ai-factory/ROADMAP.md` unchanged. Contrast the optional later Git cache repository's immutable results with current non-synced journals/queues.
3. Run local checks below; when the operator supplies the qualified wheelhouse, run the artifact and network-isolated installed gates. Include the normal review and recovery integration tests in `ci/check-linux.sh`'s existing full installed suite; exercise the installed console entry point using the installed test conventions, without importing `src/` into that process. Record exact results and leave eventual v1-08 multi-device/release work and first-party licensing question open if not qualified.

### Required Interfaces and Contracts

- The demo consumes the actual `kb` argparse API, reusable fixtures and local Git on `main`; subprocess test seams are unavailable in production. PTY automation is confined to synthetic test operators. No dependency or runtime service added.

### Requirement Evidence

Original Request offline demo, v1/v2 scope, privacy and all acceptance checks; `docs/dependencies.md` and `ci/check-linux.sh`; R1–R11.

### Error Handling and Logging

Demo failure reports assertion label/result code only, exits nonzero; secure scratch captures fixture-local journal data. Docs enumerate stable user-facing error codes and recovery state transitions.

### Tests

Demo plus full suite; include invariant Git refs/index unchanged, no branch creation or push, offline socket/exec checks, no note/source text or credentials in logs and successful rollback transcript. Use fixed fixture/seed and deterministic property profile.

### Acceptance Criteria

Real CLI offline flow and crash demonstration reproduce on approved Linux baseline and documented transitions match journal state; docs checkpoint and local gates pass; qualified gate evidence reflects actual runs only.

### Verification

`PATH="$PWD/.venv/bin:$PATH" bash ci/check-v1-06.sh`; `.venv/bin/python -m pytest -q`; `.venv/bin/python -m ruff check src tests tools`; `.venv/bin/python -m ruff format --check src tests tools`; `.venv/bin/python -m mypy`; `git diff --check`. Qualified: `.venv/bin/python tools/check_dependencies.py --phase artifacts --platform linux-x86_64-cpython312 --wheelhouse "$KB_WHEELHOUSE"` and `unshare --user --map-root-user --net -- bash ci/check-linux.sh linux-x86_64-cpython312 "$KB_WHEELHOUSE"` when provisioned.

## Phase Risks and Mitigations

- Multi-file effects are not atomic for external readers. Require quiescent/coordinated raw Git and Obsidian, protect cooperative readers, test observed interference, and keep journal evidence after any uncertain write. Unsupported filesystem or unavailable verified recovery material fails closed.
- Check dependency files remain unchanged against phase start. Document the already admitted Git/CPython/glibc/Linux baseline and existing ADR 0009 exception; require audited SPDX, maintenance, full transitive closure and hash/SBOM checks if anything would be newly admitted. No candidate tools adopted.

## Phase Completion Checklist

- Tests, local demonstration and docs checkpoint pass; qualified gates are accounted for distinctly; update only Tasks 10–12 in the index.
