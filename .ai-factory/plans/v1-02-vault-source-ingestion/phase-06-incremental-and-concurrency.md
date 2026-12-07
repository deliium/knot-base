# Phase 6: Incremental discovery and concurrency safety

Plan: [index.md](index.md)
Tasks: 19–21
Depends on: Phase 3 / Task 12; Phase 4 / Tasks 14–15; Phase 5 / Task 16

## Objective

Make vault scans incremental, deterministic and resumable; detect dirty Git worktrees
and files changed during a read; recover from interrupted runs and corrupt derived cache
without ever resetting Git or touching canonical bytes.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/domain/incremental.py` | `diff_locators`, `IncrementalPlan` from Task 11 | Reuse for node-level invalidation. |
| `src/knot_base/domain/indexes.py` | `IndexFingerprint`, `is_stale` | The exact reuse predicate for structural artifacts. |
| `src/knot_base/domain/vault.py` | `inventory_digest`, `InventoryEntry` | Change detection and checkpoint revision. |
| `src/knot_base/adapters/structural_store.py` | `FileStructuralIndex` | Artifact load/store and corruption behavior. |
| `src/knot_base/adapters/derived_store.py` | atomic JSON/bytes store | Checkpoints and pruning must use the same safety. |
| `src/knot_base/runtime/safe_read.py` | `read_regular` pins the file and checks size/mtime after reading | Application must also compare bytes against the inventory and revalidate the visible revision before publication. |
| `tests/integration/test_git_fixture.py` | local bare remote, two clones | Pattern for Git probes without network. |
| `docs/development.md` | "Git discipline", CI env vars | Never write Git state; `GIT_OPTIONAL_LOCKS=0`. |
| `docs/threat-model.md` | T8 (Git divergence/collisions) | Dirty worktree and stale approval mitigation. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/vault.py` | modify | `InventoryDelta`, `diff_inventories`, affected-note calculation. |
| `src/knot_base/domain/git.py` | create | `GitState` value and change classification. |
| `src/knot_base/domain/checkpoint.py` | create | `ScanCheckpoint` value and validation. |
| `src/knot_base/ports.py` | modify | Add `GitProbe` and extend `DerivedArtifactStore` usage; no writer capability. |
| `src/knot_base/runtime/git_state.py` | create | Read-only Git probe with no optional locks, timeout and bounded output. |
| `src/knot_base/adapters/git_probe.py` | create | Port implementation over `runtime.git_state`. |
| `src/knot_base/application/structure.py` | create | Incremental scan orchestration, reuse, checkpoints and stale-revision guard. |
| `src/knot_base/application/maintenance.py` | create | Structural cache pruning and corrupt-artifact recovery. |
| `src/knot_base/adapters/derived_store.py` | modify | `list_keys`/`prune` with prefix and symlink safety. |
| `tests/unit/test_incremental_scan.py` | create | Inventory deltas, affected notes, reuse/parse plan. |
| `tests/unit/test_git_state.py` | create | Clean/dirty/rename/missing/timeout and no-write behavior. |
| `tests/unit/test_cache_lifecycle.py` | create | Pruning, corruption recovery, checkpoint resume/discard. |
| `tests/integration/test_concurrent_modification.py` | create | File changed between inventory and parse; stale revision. |
| `tests/integration/test_repeated_scan.py` | create | Byte-identical repeat manifests and zero reparses. |

## Task 19: Add change detection and incremental scan planning

### Intent

Parse only what changed, reuse artifacts when `IndexFingerprint` matches, invalidate
referencing notes when assets change, and produce a deterministic plan before any parse.

### Implementation Steps

1. Extend `src/knot_base/domain/vault.py`:
   - `InventoryDelta(added, removed, modified, renamed, unchanged)` where each entry is a
     `VaultRelativePath` tuple sorted; `modified` when kind/media/hash/size changed.
   - `diff_inventories(previous, current) -> InventoryDelta` keyed by path; detect
     `renamed` as a removed/added pair with identical `(content_hash, kind, size)` and a
      unique match with a known hash; unknown hashes and ambiguous matches stay
      removed+added.
    - Account for changed/renamed notes and previous/current attachment ownership.
      Resolve all retained references against the current inventory so additions,
      removals and renames can change missing, ambiguous and relative resolutions
      even for owners whose bytes did not change.
   - `inventory_delta_to_payload` sorted, no timestamps.
   - `inventory_from_payload(payload) -> VaultInventory` strict decoder for persisted
     snapshots: reject unknown schema, unsorted/duplicate paths, absolute paths, invalid
     hashes and malformed git fields.
2. Create `src/knot_base/domain/checkpoint.py`:
   - `CHECKPOINT_SCHEMA_VERSION = 1`.
    - Bind checkpoint records to checkout identity, inventory digest, rules and
      parser/IR/manifest versions. Store bounded per-note completion records with a
      verified artifact key and digest. Reconstruct path ordering and counts on load;
      do not rewrite a growing list after every note or mark failed notes complete.
3. Create `src/knot_base/application/structure.py`:
    - `StructureScanRequest(vault_fingerprint, inventory, note_reader, parser,
      structural_index, artifact_store, checkpoint_store, full_rebuild: bool = False)`;
      define a narrow guarded-note-reader port and wire it in bootstrap.
      `vault_fingerprint` scopes XDG keys and is
     never serialized into public manifests.
   - `scan_structure(request) -> Result[StructureScanResult(manifests, parsed, reused,
     skipped, diagnostics, checkpoint)]`.
    - Read the previous inventory and manifest references from one published generation;
      a missing/corrupt pointer is a cold start. Work on immutable objects and a candidate
      generation. Separate generation construction from publication. Task 19 exercises
      the pointer commit with a fake validator; Task 20 supplies the real guard before
      Task 22 exposes publication through the CLI.
    - In path order, first load path-independent IR metadata by raw hash and parser/IR
      versions (Task 12). On a miss, guarded-read and verify exact bytes before parsing.
      Classify all identities from those results, then resolve links and compute
      per-owner assets. Skip structural trees for unverified, duplicate or invalid
      identities; keep their parse and link diagnostics.
      Read one full IR at a time for structural assembly; keep only the compact
      frontmatter/anchor/reference inputs needed for vault-wide passes. Bound those
      inputs and mark reports incomplete if a cap prevents examining the full note set.
    - Compute each current `IndexFingerprint`, then reuse the verified tree envelope
      only when it matches. Build the current manifest using current path and link
      findings; path or diagnostic changes do not imply a different tree. On an
      asset-only fingerprint change, publish the new fingerprint/manifest and reuse
      the verified path-independent IR and byte-derived tree when possible.
    - On note edits, compare previous and current locators and report semantic
      correspondence separately from stale ID/span invalidation. Cold, warm and
      forced rebuilds must produce identical manifests for the same inputs.
   - `full_rebuild=True` ignores previous artifacts but still writes atomically.
   - Any parser/tree `Err` becomes a per-note failed entry with a bounded diagnostic; a
     scan-level `Err` is reserved for invalid arguments, unsafe root, I/O and stale
     revision.
4. Add `tests/unit/test_incremental_scan.py`:
   - unchanged inventory → zero parses, all reuse, identical manifests;
   - one changed note → exactly that note parsed; others reused;
    - changed attachment → only owner fingerprints/manifests are invalidated; cached
      parse metadata prevents unnecessary parsing;
   - removed note → artifact pruned by Task 21 (assert the plan marks it);
    - rename with unchanged bytes/UUID retains tree IDs; different relative
      resolution at the new path is reflected in the new manifest;
    - a new duplicate basename or previously missing target changes an unchanged
      owner's resolution without reparsing the owner;
   - duplicate/invalid identity → skipped with a diagnostic, no tree;
   - parser failure on one note → other notes still complete; failed count recorded;
   - checkpoint written after each note and contains the current inventory digest.
5. Add `tests/integration/test_repeated_scan.py`:
   - run `scan_structure` twice over a copied fixture vault; assert byte-identical
     manifest payloads, second run parses zero notes and the vault hashes are unchanged.

### Required Interfaces and Contracts

- Change detection is content-based, not mtime-based. A touched-but-identical file is
  unchanged; a same-size different-byte file is changed.
- `IndexFingerprint` is the tree-envelope reuse predicate. Parse metadata is a
  separate, earlier cache of raw-byte parsing, with no path or asset dependencies.
- Plan ordering is by code point path; no sets leak into output ordering.
- A parse failure never aborts the whole vault scan.

### Requirement Evidence

- Original Request Required scope 7; Acceptance criteria 1; Additional acceptance checks
  (unchanged article/path rename, changed sections invalidate appropriate entries).
- v1-01 `IndexFingerprint` and `tests/unit/test_indexes.py`.

### Error Handling and Logging

- Per-note failures are diagnostics with codes, not tracebacks. Scan-level `STALE_REVISION`
  is handled in Task 20.
- Logs contain counts and note ids only; no paths or content.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_incremental_scan.py tests/integration/test_repeated_scan.py`
- `.venv/bin/python -m mypy src/knot_base/application/structure.py src/knot_base/domain/checkpoint.py`

### Acceptance Criteria

- A second unchanged scan parses zero notes and emits byte-identical manifests.
- A changed note reparses only changed input; asset changes invalidate the affected
  fingerprint without unnecessary parsing. Rename preserves UUID/tree and updates links.

### Verification

- `.venv/bin/python -m pytest -q tests/integration/test_repeated_scan.py`
- Expected: second run `parsed == 0`, `reused == notes`, manifests identical.

## Task 20: Guard against dirty Git and concurrent vault changes

### Intent

Detect a changing vault before it can produce misleading drafts. Git queries are
read-only, bounded and never refresh the index; stale reads are retried once, then fail.

### Implementation Steps

1. Create `src/knot_base/domain/git.py`:
   - `GitState(available, head, branch, dirty, changed_paths, truncated, reason)`.
   - `head` is `None` or 40/64 lowercase hex; `dirty` is `None` when unavailable;
     `changed_paths` sorted relative paths; `reason` is a stable code
     (`not_a_repository`, `git_missing`, `timeout`, `output_truncated`, `invalid_output`).
   - `intersects_paths(state, paths) -> bool`.
2. Add `GitProbe(Protocol)` to `ports.py`:
   ```python
   class GitProbe(Protocol):
       def probe(self, root: Path) -> Result[GitState]: ...
   ```
3. Create `src/knot_base/runtime/git_state.py`:
   - `probe_git(root: Path, *, timeout_seconds: float = 10.0, max_paths: int = 1000) ->
     Result[GitState]`.
    - Use fixed argv, a verified checkout working directory, `shell=False`,
      bounded stdout/stderr reads and a wall-clock timeout that terminates and reaps
      the child on timeout/overflow. Use a minimal environment with
     `GIT_OPTIONAL_LOCKS=0`, `LC_ALL=C`, `TZ=UTC`, `GIT_TERMINAL_PROMPT=0`,
     `GIT_ASKPASS=/bin/false` (if present) and no inherited proxies.
   - Commands: `git rev-parse --verify HEAD`; `git symbolic-ref --short -q HEAD`;
      `git --no-optional-locks -c core.fsmonitor=false status --porcelain=v1 -z
      --untracked-files=all --ignore-submodules=all`. Identify the actual Git top-level
      with `rev-parse --show-toplevel`, map statuses into vault-relative scope or
      report unknown if the binding cannot be verified.
   - Parse NUL records; handle `R`/`C` rename records with two paths; convert to
     `VaultRelativePath` and skip invalid/absolute paths with `invalid_output`; cap at
     `max_paths` and set `truncated=True`.
   - Missing binary/not-a-repo/timeout returns `Ok(GitState(available=False, ...))` rather
     than failing the scan; an unexpected I/O failure returns `Err("IO_FAILURE")`.
   - The module must not call `reset`, `clean`, `checkout`, `add`, `commit` or `push`.
      Test that only the allowed fixed read-only invocations appear.
4. Create `src/knot_base/adapters/git_probe.py` implementing the port over `runtime`.
5. Integrate in `src/knot_base/application/structure.py` and
   `application/identity_plan.py`:
   - probe before the scan; record `git_head`/`git_dirty`;
    - Immediately before advancing `latest` or publishing drafts, revalidate root
      device/inode, the versioned inventory, relevant hashes (including cache hits),
      and Git observation. Register additions/removals as well as changed bytes; UUID
      uniqueness relies on the scanned note set. Retry the whole snapshot once on
      change; if it remains unstable, return `STALE_REVISION` with no publication.
    - Unrelated dirt may proceed with a warning; intersecting dirt blocks draft
      publication. Truncated, invalid or failed Git probes cannot prove disjointness:
      report findings and withhold persisted drafts when Git status is unknown.
      For a verified non-Git root, bind the draft to checkout identity and content
      with an explicit Git-unavailable field. Read-only inspection remains available.
    - Hold a descriptor-relative, bounded per-checkout lock in the derived store
      across cache construction/publication/pruning and
      across lookup-or-publish of a draft set. Under the lock, revalidate the current
      base before returning/reusing any committed draft. These checks confirm observed
      versions; they do not prevent future edits or substitute for v1-05 validation.
6. Add `tests/unit/test_git_state.py`:
   - clean/dirty/untracked/rename records parse; spaces and Unicode paths survive;
   - missing git/not a repository/timeout → `available=False` with the right reason;
   - output truncation sets `truncated` and caps paths;
   - the probe never changes `.git/index` mtime/hash (snapshot before/after);
   - only read-only verbs are present in the source;
   - proxy/prompt environment is not inherited.
7. Add `tests/integration/test_concurrent_modification.py`:
   - inventory a fixture, modify a note, then parse; assert one retry and either a fresh
     tree or `STALE_REVISION`, never a stale manifest;
   - modify an unrelated file → scan succeeds with a warning;
    - change HEAD between both attempts, introduce an intersecting untracked path,
      truncate Git status, or replace a note on a cache hit; assert no stale
      generation or draft is published;
   - assert `git status` in the fixture is unchanged after the operation.

### Required Interfaces and Contracts

- Git is read-only: no reset/clean/checkout/add/commit/push and no index refresh.
- Dirty state is visible but not automatically fatal; intersecting concurrent changes are
  fatal before a draft/manifest is finalized.
- `STALE_REVISION` is the only failure for a changed base; no partial approved-looking
  output.

### Requirement Evidence

- Original Request Required scope 9; Acceptance criteria 5; `docs/threat-model.md` T8.
- v1-01 `STALE_REVISION` error code and approval binding.

### Error Handling and Logging

- `STALE_REVISION`, `IO_FAILURE`, `INVALID_ARGUMENT`; Git unavailability is a warning.
- No command output, path list or Git diff is logged; counts and codes only.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_git_state.py tests/integration/test_concurrent_modification.py`
- `.venv/bin/python -m mypy src/knot_base/runtime/git_state.py src/knot_base/adapters/git_probe.py`

### Acceptance Criteria

- A concurrent note change cannot yield a stale manifest or draft; an unrelated change is
  reported and tolerated; Git index state is untouched.
- The probe never executes a mutating Git verb.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_git_state.py tests/integration/test_concurrent_modification.py`
- Expected: all pass; `.git/index` hash is identical before/after each probe.

## Task 21: Harden derived cache lifecycle and recovery

### Intent

Bound disk use, recover from interrupted scans and corrupt artifacts, and never delete
outside the structural cache prefix.

### Implementation Steps

1. Extend `src/knot_base/adapters/derived_store.py`:
   - `list_keys(prefix: CacheKey) -> Result[tuple[CacheKey, ...]]` with a depth/count cap
     (`MAX_CACHE_KEYS = 100_000`), no symlink following, sorted output.
    - Add `list_keys`/`prune` to the derived-store port. Traverse only the validated
      per-checkout structural/checkpoint prefixes; refuse root deletion and symlinks.
      Under the publication lock preserve all objects referenced by the latest
      generation or a resumable checkpoint. If enumeration is incomplete, do not prune.
2. Create `src/knot_base/application/maintenance.py`:
   - `prune_structural_cache(store, vault_fingerprint, keep_keys) -> Result[PruneResult]`.
    - Reject corrupt artifacts; rebuild from verified inputs and publish a valid
      generation. Reclaim obsolete data under the lock rather than deleting a file
      while another scan may reference it.
    - Resume only matching, strictly decoded checkpoint records whose referenced
      artifacts still decode and match the expected fingerprint and digest. Discard
      malformed, mismatched or dangling records with `checkpoint_discarded`.
    - Treat `MAX_STRUCTURAL_CACHE_BYTES = 512 MiB` as a reporting threshold; if exceeded, emit
     `cache_size_exceeded` and report the unreferenced/prunable bytes. Never delete
     referenced artifacts automatically.
3. Add `MAX_STRUCTURAL_CACHE_BYTES` and `MAX_CACHE_KEYS` to `domain/limits.py`; add
   `cache_size_exceeded` to `DiagnosticCode`.
4. Add `tests/unit/test_cache_lifecycle.py`:
   - unreferenced structural keys are pruned; referenced keys remain;
   - `prune` refuses a path outside the prefix, a symlinked key and root deletion;
    - corrupt tree artifact is rejected and rebuilt using verified IR if available;
      corrupt parse metadata is rejected and reparsed from verified bytes;
   - valid checkpoint resumes at the next path; wrong digest discards it;
   - corrupt checkpoint is discarded with a diagnostic;
   - no source blob is pruned (sources prefix is out of scope);
   - size-limit reporting does not delete referenced artifacts;
   - prune is idempotent and counts are deterministic.
5. Add a recovery scenario in `tests/integration/test_concurrent_modification.py`:
    - interrupt before/after checkpoint and before publication → resume to the same
      manifests, with old `latest` visible until the new run commits; concurrent
      prune and scan cannot delete a referenced artifact; no duplicate staging.
6. Confirm no Git cleanup is used for cache recovery (no `git clean/reset`).

### Required Interfaces and Contracts

- Only derived structural artifacts and checkpoints are pruned. Source blobs and identity
  drafts are user-visible candidates and are kept until an explicit future cleanup policy.
- A corrupt artifact is rejected and rebuilt from verified input.
- Pruning is prefix-scoped, symlink-safe and deterministic.

### Requirement Evidence

- Original Request Required scope 7 (interruption/resume, precise invalidation) and 9.
- `docs/vault-format.md`: local caches are rebuildable; canonical vault wins.

### Error Handling and Logging

- `PruneResult` counts only; unsafe deletes return `UNSAFE_PATH`; corrupt entries emit
  `cache_corrupt`/`checkpoint_discarded`; no path list is logged.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_cache_lifecycle.py tests/integration/test_concurrent_modification.py`
- `.venv/bin/python -m mypy src/knot_base/application/maintenance.py src/knot_base/adapters/derived_store.py`

### Acceptance Criteria

- Interrupted scans resume and converge to the same manifests; corrupt artifacts and
  checkpoints are safely discarded; cache pruning cannot escape its prefix.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_cache_lifecycle.py`
- Expected: all pass; source blobs and drafts remain after structural pruning.

## Phase Scope and Offline Demonstration

- **In scope:** inventory/node diffs, reuse fingerprints, checkpoints, read-only Git
  probing, stale-revision handling, cache pruning/recovery.
- **Out of scope:** approval/apply/recovery journal, Git sync/merge/push, lexical/semantic
  index population.
- **Licensing:** no dependency; Git is invoked as a read-only system command.
- **Small offline demonstration:** scan the fixture vault twice and show `parsed: 0` on
  the second run; touch a note without changing bytes and show reuse; modify a table cell
  and show only that note reparsed; interrupt after one note and resume to the same
  manifests.

## Phase Performance and Security Boundaries

- Inventory and node diffs are O(entries + nodes) with dict lookups; checkpoints and
  manifests are written once per note with bounded JSON size. Validation rechecks the
  current inventory even on cache hits; parser reuse does not imply validation-free I/O.
- Git probing is read-only, timeout-bounded, output-capped and environment-sanitized;
  concurrent changes yield `STALE_REVISION` rather than a stale artifact.
- Cache pruning is prefix-scoped, symlink-safe and bounded by `MAX_CACHE_KEYS`; only
  derived structural artifacts/checkpoints are removed.

## Phase Risks and Mitigations

- Risk: mtime-based change detection misses edits.
  Mitigation: content hashes only; `IndexFingerprint` equality.
- Risk: a Git probe refreshes the index and dirties the worktree.
  Mitigation: `GIT_OPTIONAL_LOCKS=0`, `--no-optional-locks`, read-only verbs and an
  index-hash test.
- Risk: cache pruning deletes a referenced artifact or user source.
  Mitigation: prefix-scoped keep sets, no source-prefix pruning, symlink refusal and
  idempotency tests.
- Risk: a partial scan looks complete.
  Mitigation: checkpoint only after a verified artifact; final stale re-probe; failed
  notes counted and reported.

## Phase Completion Checklist

- Repeated scans reuse unchanged artifacts and parse only affected notes.
- Dirty/concurrent Git states are detected before drafts; Git index is untouched.
- Interrupted scans resume; corrupt cache is rebuilt; pruning is prefix-safe.
- `index.md` task checkboxes are updated immediately after verified completion.
