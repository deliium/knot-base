# Phase 3: CLI preflight and journal

Plan: [index.md](index.md)  
Tasks: 7–9  
Depends on: Phase 2 / Tasks 4–6

## Objective

Expose review commands, implement fail-closed Git and vault coordination, and make authorized transaction preparation durable without enabling production canonical apply yet.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/cli.py`, `bootstrap.py` | argparse, `compile show`, `compose_review`, `compose_apply` | Normal CLI and narrow composition; no existing live writer |
| `src/knot_base/runtime/git_state.py`, `domain/git.py` | `probe_git`, `_probe_paths`, `GitState` | Current probe is read-only and deliberately loses some statuses; insufficient for authoritative apply |
| `src/knot_base/runtime/safe_read.py`, `paths.py`, `safe_walk.py` | `open_root`, `hash_regular`, `identify_vault`, `check_isolated`, `walk_nodes` | Reuse guarded reads; wire scratch exclusion and pinned inventory |
| `src/knot_base/adapters/derived_store.py`, `retrieval_fts.py` | `advisory_lock`, `_atomic_write`, generation publication | Existing advisory/durable local patterns, separate from authority |
| `tests/unit/test_git_state.py`, `test_safe_read.py` | Index stays unchanged; fd/symlink/race cases | Existing defenses must remain valid |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/cli.py`, `src/knot_base/bootstrap.py` | Modify | CLI and typed test bindings; activate production stateful review/apply in Task 11 |
| `src/knot_base/runtime/git_state.py`, `src/knot_base/domain/git.py` | Modify | New apply-specific strict Git observation |
| `src/knot_base/runtime/safe_walk.py` | Modify | Exclude only the reserved root scratch directory from coherent inventories after the independent lease/marker check |
| `src/knot_base/runtime/vault_coordination.py`, `runtime/transaction_fs.py` | Create | Shared/exclusive root lock, guarded pending check, narrowly scoped Linux filesystem primitives |
| `src/knot_base/adapters/apply_journal.py` | Create | Bounded, durable records, preimages, postimages and transaction state |
| `tests/integration/test_proposals_cli.py`, `tests/unit/test_apply_git.py`, `test_apply_journal.py`, `test_transaction_fs.py` | Create | CLI, Git, filesystem and journal fault coverage |

## Task 7: Expose the review CLI

### Intent

Make exact review possible offline through the existing command entry point, with no shortcuts around human review.

### Implementation Steps

1. Add argparse `kb proposals stage --origin compiler --proposal ID --version N`, `stage --origin identity --draft-set DIGEST` and `stage --origin operator --manifest ABSOLUTE_PATH`; mutually exclusive selectors; use existing vault/XDG resolution. Stage creates only local intent data, logs no input contents. `list` sorts by stable proposal/version with bounded pages; `show --proposal ID --version N [--section structure|coverage|assets|links|audit]`; `diff --proposal ID --version N [--operation OP] [--cursor CURSOR]`. `show`/`diff` and `list` open read-only stores without initializing cache or state.
2. Add `approve --proposal ID --version N --digest SHA256` and `reject` with same selectors plus repeatable `--exclude OP` for child selection and an interactive reason input. Expose `apply --proposal ID --version N --digest SHA256` and top-level `kb apply` as an alias; define `kb recover --transaction ID --status|--rollback|--finalize` (mutually exclusive). Test flows through injected ports. Until Task 11, production stage/approve/reject/apply and mutating recovery return `UNAVAILABLE` before opening or changing state. Read-only history uses existing local records without creating directories; any live validation not yet wired is unavailable. Audit inspection is opt-in.
3. Preserve current CLI Result/error JSON envelope and avoid changing `kb compile` or existing read commands. Mutating `--json` means structured results, with confirmation still on the controlling TTY; content never appears in logs. Do not expose fault injection flags, tokens, arbitrary path scope or noninteractive approval.

### Required Interfaces and Contracts

- Existing `--vault ABSOLUTE_PATH`, stdout result schema and exit handling; `--digest` is the v2 review digest, never the compiler's pre-projection digest. `show` returns a versioned projection with the review digest so scripted read-only tools can point users to it.
- Safe CLI parsing and bootstrap are the only edge; a future Obsidian adapter consumes projections and typed intents, never requests a vault-write handle.

### Requirement Evidence

Original Request goal, HHKR 7, required scope 2/8/10; R2/R4/R8/R9. CLI shape is additive.

### Error Handling and Logging

Return existing JSON envelope with fixed error codes for bad selectors, absent TTY, out-of-date approvals and pending recovery. DEBUG command/opaque ID; INFO exact transition or outcome; WARN typed code. No terminal escape leakage.

### Tests

Use real subprocess CLI for help and invalid selectors, and injected application ports for fixture list/show/diff and PTY review tests. Assert production state-changing verbs refuse before store initialization. Task 11 reruns valid review and recovery through the real production CLI.

### Acceptance Criteria

Injected review routes can inspect and select exact fixture revisions, and disabled production verbs leave the vault and XDG state unchanged until the real coordination and capability wiring lands.

### Verification

`.venv/bin/python -m pytest -q tests/integration/test_proposals_cli.py tests/integration/test_compiler_cli.py`; `.venv/bin/kb proposals --help`; expect documented subcommands and preserved predecessors.

## Task 8: Coordinate Git preflight and vault access

### Intent

Detect unsafe Git/vault conditions for legitimate local use and serialize Knot Base access across process and XDG boundaries.

### Implementation Steps

1. Add `probe_apply_git(root, root_fd)` in the runtime with full, bounded, fixed read-only Git calls. Bind top-level Git directory and checked vault root; allow only a normal local checkout rooted at the vault, symbolic `refs/heads/main`, valid HEAD and complete NUL-delimited path/status records. Keep existing `probe_git` contract. Refuse detached/unborn/nested/non-main repositories, alternate Git directories/worktrees, active merge/rebase/sequencer/cherry-pick/revert/bisect, unmerged stages, index/ref locks, submodule/gitlink and sparse/split-index layouts for touched paths (refuse unsupported layouts globally when visibility is incomplete). Read and hash index separately, before and after observations, and bind operation-state markers; no commit/stash/read-tree/index refresh, branch, reset, fetch/clean, push or pull.
2. Disable optional locks, fsmonitor, pagers, hooks/callbacks, arbitrary environment overrides and prompts. Use a vetted Git binary and fixed argv, minimal child environment and read-only command modes. Read repository configuration with include expansion disabled and reject non-local includes, configured executable filters/drivers and unsupported repository layouts before invoking status; don't run a fallback command that might execute them. Bound stdout/stderr and time; refuse partial or malformed output, including unknown Git status codes. Treat an unrelated stable dirty/untracked path as allowed only if outside approved effects/parents/dependencies and permitted by the complete baseline; affected staged changes block. Baseline tracked unstaged source edits are permitted only if captured and explicitly displayed at both confirmations. Conflicted state or a changed HEAD/index/checkpoint before mutation blocks.
3. Add a nonblocking `flock` on a pinned, ordinary root-directory FD (not an `O_PATH` FD). Exclusive for review transitions/claim/apply/recovery; shared for coherent new snapshot/review/index publication; always root then subordinate lock. Bind the configured root and descriptor identity; use the same root FD for guarded inventory, parent and target checks. Verify root identity and `.kb-txn` independently before opening an ordinary session, even with a different XDG environment. Reserve the root-only name in `safe_walk.py` and in path validation; an unexpected object of any type at the reserved name blocks instead of being silently filtered. Allow only `recover --status`, `--rollback` or `--finalize` when pending. Raw Git and Obsidian do not honor this lock; require paused/coordinated external writers. No Git lock writes.
4. Provide a full strict observation for staging/approval and for the apply preflight, final before-user-file-write barrier and before commit. Between effects confirm the pinned binding, HEAD/index/operation-state markers and guarded preconditions for the next affected paths; avoid full Git status on each step. At final validation compare unaffected statuses and authoritative content to baseline, and affected paths to reviewed postimages; do not compare status bytes from the transaction's own effects literally. Ignore exactly the verified transaction's reserved untracked scratch name only after checking ownership; a pre-existing tracked or unsafe scratch is a conflict.

### Required Interfaces and Contracts

- `GitApplyObservation(head, index_digest, statuses, cleanliness, git_root_identity, operation_markers)` plus a canonical checkpoint digest. After mutation starts compare invariant HEAD/index/markers and unaffected external state; the journal's own status effects are expected. Recovery classifies files from bytes/identity, never Git history.
- `open_vault_lease(root, mode) -> context manager` pins device/inode and refuses unsupported advisory locking; `check_pending(root_fd)` is read-only. Names under `.kb-txn` are reserved and excluded only through an internal hard-coded scratch rule; check them explicitly, never accept them from a proposal.

### Requirement Evidence

Original Request HHKR 2/4/6 and required scope 5–6/9; ADR 0003, threat model T2/T6/T8/T19, reconciliation R5/R8/R10/R11.

### Error Handling and Logging

`GIT_CONFLICT`, `STALE_REVISION`, `DESTINATION_CONFLICT`, `UNAVAILABLE`, `UNSAFE_PATH`, `BUSY`, `RECOVERY_REQUIRED`; DEBUG phase and dirty/changed counts, WARN typed errors and no subprocess stderr or dirty filenames.

### Tests

Real isolated `git init -b main` repositories: clean, safe unrelated dirty/untracked, tracked exact dirty source, affected staged change, index/HEAD changes, conflict/unmerged, detached and busy states, non-UTF-8/truncated status, disabled helper sentinel and no `.git` changes. Test raw Git pull from an offline local origin completing at the before-write barrier; deliberate mid-transaction interference is covered by Task 10. Two processes with different XDG state settings must contend on the same root. Verify a substituted root path does not cause the scan to switch descriptors, the strict observation is passed to the snapshot without calling the legacy probe, and an unknown reserved entry cannot disappear from preflight.

### Acceptance Criteria

Known conflicts and before-write Git drift cannot prepare a mutation; no hidden Git writes or network; same-root Knot Base operations serialize irrespective of configured runtime directory.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_git_state.py tests/unit/test_apply_git.py tests/unit/test_transaction_fs.py`; compare Git index/ref bytes before and after the real preflight checks.

## Task 9: Implement durable preparation

### Intent

Securely stage enough evidence and data for deterministic compensation before changing any canonical user file.

### Implementation Steps

1. Design immutable `TxnManifest(version, transaction_id, approval/digest, checkout, checkpoint, state_root_id, ordered step effects, pre/post hashes and length, modes, parent identities, XDG blob refs, scratch identities)`. Use a private XDG state directory outside Git and the vault. Read verified postimages from XDG; write independent preimages (regular bytes and mode; refuse unsupported ownership/ACL/xattrs/special modes), explicit absence proofs and directory intents. Retain originals independently of optional Git history. Stage and sync the pre/postimages and manifest, including directories that were created. Publish strictly sequenced immutable journal events with no clobber, a predecessor digest, file `fsync` and parent-directory `fsync`. If publication is uncertain, verify the exact intended sequence/record and re-sync the file and directory before advancing. Never overwrite an existing event, count readback as durability, or emit a different event at that sequence. When durability cannot be established, stop and preserve all recovery evidence.
2. Prepare `.kb-txn` as a private same-device staging/quarantine directory after claim and complete preflight, initially excluding all user-file changes. Persist an XDG `PREPARING` record before scratch; fsync marker file and root directory. Cross-check the marker (transaction and opaque XDG root identity, no absolute path) against manifest and current checkout. Existing unrecognized/symlinked/tracked `.kb-txn` or incomplete foreign scratch blocks; never adopt/delete user files from it. Stage postimages under XDG then copy into checked same-device scratch and fsync, because XDG may be on a different mount. Prepare directory objects in scratch and record their identity before installation. Do not touch `.git`; document the transient untracked reserved directory and its exclusion from KB inventory/status digest rules.
3. Keep `runtime/transaction_fs.py` private to the sole writer and normal-user-safe: reopen/check parent identity/root and compare actual device, ceilings and modes; descriptor-relative no-follow lookup; operations limited to journal-derived scratch/target names; same-mount non-clobber rename (`renameat2` `RENAME_NOREPLACE` via admitted Linux/glibc using stdlib `ctypes` with fixed argtypes/errno, no dynamic library discovery from input). Verify support on scratch before user-file mutation; unsupported ABI/filesystem becomes `UNAVAILABLE`, no overwrite fallback. Hold and verify directory FDs, parent ancestry and metadata immediately before effects. `fsync` file then relevant source and destination dirs, making durable intent for each planned write explicit.
4. End successful preparation at `PREPARED`. Require sufficient resource budget for all staged data; check space/inodes as best effort and preserve the ability to infer recovery when a later journal write fails (`ENOSPC` does not invalidate durable PREPARED/step intents). Keep files until an identified terminal outcome and verified cleanup. A crash before PREPARED allows cleanup only of safely identified owned scratch, otherwise explicit operator reconciliation. Never clean ambiguous artifacts.

### Required Interfaces and Contracts

- `prepare(validated, sealed_claim, lease) -> Result[PreparedTxn]`, `append_event(expected_seq, event)`, `read_verified_journal(id) -> Result[TxnState]`; events `PREPARING`, `PREPARED`, `STEP_INTENT`, `STEP_DONE`, `ABORTED_NO_EFFECT`, `COMMITTED`, `ROLLBACK_INTENT`, `ROLLBACK_DONE`, `ROLLED_BACK`, `RECOVERY_REQUIRED`. A valid observed journal prefix is not proof of its durability following a failed sync. Task 10 defines the exact continuation. Never accept a path from private event text without replaying strict manifest decoding.
- Verification/persistence failure after claim consumes that revision, even with no user writes. Active scratch is a vault-root recovery signal; missing/corrupt XDG state or wrong XDG mapping blocks rather than being regenerated. Runtime cleanup cannot remove active records or audited originals.

### Requirement Evidence

Original Request HHKR 4–6 and required scope 3/5/6/9/10; ADR 0003, threat model T2/T3/T8/T14; R5/R8/R10/R11.

### Error Handling and Logging

`UNSAFE_PATH`, `DESTINATION_CONFLICT`, `IO_FAILURE`, `UNAVAILABLE`, `RECOVERY_REQUIRED`; DEBUG durable sequence and operation ID, WARN phase and code, typed errno in protected audit only.

### Tests

TDD interrupted journal publish before/after fsync, fsync errors, corrupt/torn event, missing/mismatched sidecar, wrong XDG, symlink or parent swap, local scratch collision, unsupported rename/filesystem, changed expected length and disk full before PREPARED. Assert exact Git/target snapshots and inspectable XDG record; test two-device topology with a fake mount check and optional CI-supported fixture where available.

### Acceptance Criteria

A verified PREPARED record proves ownership, exact effects and recoverable original/postimage bytes. Faults in preparation leave canonical user files untouched; unknown artifacts remain intact and block automatically.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_apply_journal.py tests/unit/test_transaction_fs.py`; `.venv/bin/python -m mypy`; expect all preparation barriers covered.

## Phase Risks and Mitigations

- Shared lock and marker are for cooperating readers; external editors can see intermediate state after activation. Cap Git output, held file descriptors and staged bytes, and refuse unsupported filesystems. XDG may be on another mount; only the bounded scratch copies are in the vault.
- License check: no package changes (`git diff --exit-code "$phase_base" -- pyproject.toml requirements/` against this phase's starting commit). At eventual qualification record exact Linux/glibc and Git versions, SPDX provenance and maintenance for the already qualified platform surface; the tested local ABI is not evidence for another platform.

## Phase Completion Checklist

- Tasks 7–9 pass their Linux checks, no production canonical mutation enabled; update only Tasks 7–9 in the index.
