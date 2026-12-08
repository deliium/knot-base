# Phase 4: Portable cache and sync

Plan: [index.md](index.md)  
Tasks: 10–12  
Depends on: Phase 3 / Task 9; details below.

## Objective

Two independent clones verify local Git state and optionally reuse immutable computation records without sharing XDG state, performing Git mutations, or transferring authority.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/ports.py`, `domain/records.py`, `domain/identity.py` | `CacheStore.get/put`, `BlobRef`, `CacheKey` | Reuse existing typed seam; there is no Git product cache implementation here. |
| `src/knot_base/runtime/git_state.py`, `adapters/git_probe.py` | `probe_git`, `probe_apply_git`, `RuntimeGitProbe` | Extend read-only observation independently of apply authorization. |
| `src/knot_base/adapters/derived_store.py`, `runtime/{safe_read,transaction_fs}.py` | `DerivedStore._atomic_write`, `rename_noreplace`, `fsync_directory`, pinned guarded reads | Ordinary derived writes replace one file; portable publication needs the existing no-replace directory primitive. |
| `tests/integration/test_eval_compiler_stage.py`, `tests/fixtures/knowledge-vault/`, `tests/fixtures/compiler-vault/` | Atlas and typed/asset fixtures | Reuse existing inputs, cloned only in disposable tests. |

## Files to Change

| Path | Action | Responsibility |
|---|---|---|
| `src/knot_base/domain/portable_cache.py`, `adapters/portable_cache.py`, `application/cache_workflow.py` | Create | Strict artifact format, Git checkout-backed cache, optional producer/consumer and read-only inspection. |
| `src/knot_base/adapters/derived_store.py`, `runtime/settings.py`, `bootstrap.py`, `cli.py` | Modify | Constrained immutable publication, explicit cache settings and narrow composition/CLI. |
| `src/knot_base/runtime/git_state.py`, `domain/git.py`, `application/sync_verify.py` | Modify / create sync module | Bounded read-only comparison and local consistency checks. |
| `tests/unit/test_portable_cache.py`, `tests/property/test_portable_cache.py`, `tests/integration/test_sync_verify.py`, `tests/integration/test_two_clone_workflow.py`, `ci/check-v1-08.sh` | Create | Fail-closed cache validation and operator-driven local convergence. |
| `tests/architecture/test_derived_write_boundary.py`, `tests/architecture/test_write_boundary.py` | Modify | Prove isolated publication root and preserve canonical capability separation. |

## Task 10: Implement immutable opt-in cache

### Intent
Reuse a small portable computation result with exact provenance and no canonical write capabilities.

### Implementation Steps
1. Define `PortableCacheInputsV1` and `CacheManifestV1` with canonical UTF-8 JSON (sorted keys, compact separators, no duplicate or unknown fields, integer-only counts, strict schema/version). Derive `CacheKey` by SHA-256 over canonical input bytes. Include input source content hash, sorted asset `(relative_path_hash, sha256)` pairs, parser/schema/algorithm versions, model identifier/artifact digest and prompt digest (`null` in baseline), normalized allowlisted settings, and a reviewed per-vault random opaque scope ID shared only by explicit provisioning. Include path-derived hash only where computation depends on it. No checkout inode, Git HEAD or machine path in the portable key.
2. First supported artifact is `protected_block_stats_v1`: aggregate counts and byte totals by allowlisted structural kind, computed on demand from a guarded source plus validated tree. Consume it only for optional coverage diagnostics; skip recomputing statistics on a valid hit. It cannot provide spans, authorize edits, replace lineage verification or become a compiler/apply input. No raw notes, prompt text, filenames, excerpts, embeddings, inference responses, proposals, receipts or secrets. A matching digest proves integrity, not producer trust; only explicitly opted-in private checkouts are eligible. Content hashes themselves can be sensitive.
3. Implement `GitCheckoutCacheStore(CacheStore)` over a dedicated existing private `main` checkout. Keep raw writes in `derived_store.py` behind a dedicated object-publication entry point; do not give the cache adapter general overwrite/prune operations for the Git root. Admit only `objects/<first-two>/<key>/manifest.json` and `payload.json`; payload SHA-256 and byte length live in the manifest. Write the pair into one same-filesystem staged directory and fsync file and staging directory descriptors. Use `runtime/transaction_fs.py:rename_noreplace` between pinned staging and destination parents, then fsync destination and staging parents. On `DESTINATION_CONFLICT`, re-open with guarded reads: an exact validated pair is idempotent success; conflicting or incomplete content is reported and left untouched. If atomic no-replace is `UNAVAILABLE` or staging crosses devices, refuse writes; there is no `os.replace` fallback. Keep locks and staging outside the Git checkout under private XDG cache keyed by checkout fingerprint. Git add/commit/pull/push is operator work; cache reads never invoke Git filters or execute data.
4. Validate cache root before opening: staged path absolute, dedicated real Git top-level (normal checkout only), non-overlapping with canonical vault, XDG, and their resolved roots; deny symlink/hard-link/special-file escapes, cross-device dereference and `.git` target writes; revalidate pinned root before mutation. Bind a fixed hidden-free object layout; cap each manifest/payload to 16 KiB and status enumeration at 10,000 objects. Interrupted writes leave no readable partial artifact; clean only own pending local state.
5. Compose disabled by default; opt in via `runtime/settings.py` with explicit private checkout path and scope ID. For writes additionally require explicit `kb cache populate --note <uuid>` on the selected vault, not a side effect of search/compiler. Expose `kb cache status`, and `kb cache gc --dry-run` only: compare stored keys to keys calculated for the complete current vault projection and supported settings; count malformed/oversize and keys not referenced by that projection. Label capped/incomplete inventory as unknown and never imply global reachability across devices or Git history. Never delete or recommend history rewrite. Use counts, not contents, in shareable logs.

### Required Interfaces and Contracts
Existing `get(CacheKey) -> Result[BlobRef | None]` and `put(CacheKey, bytes) -> Result[BlobRef]` stay compatible; typed adapter read also validates manifest against current full `PortableCacheInputsV1` and the referenced payload. Disabled/absent/mismatch/corrupt all yield local computation for automatic consumers; reason distinguishable in status. Explicit populate returns error on invalid configuration or immutable-key conflict; no cache hit can mint a permit. Timing is bounded by existing source budgets and manifest caps; lookup is constant in object count.

### Requirement Evidence
Original Request Required 4 and HHKR 2–3; project canonical write/derived store rules. Test same inputs across devices; change source/asset/algorithm/scope individually and prove miss; present same-key corrupt pack and prove fallback. Git-backed means ordinary worktree files synchronized manually, not Git’s object format as an application API.

### Error Handling and Logging
`DEBUG` reason enum and hit/miss counters, `WARN` corruption/disabled explicit request, `ERROR` root overlap or immutable conflict. Do not emit payloads, fingerprints, private paths, configs, or Git URLs on stderr.

### Tests
`tests/unit/test_portable_cache.py`: two roots, disabled, invalid schemas, wrong digests, partial publication and retry, root aliasing, no-replace unsupported, cross-device refusal, concurrent identical/conflicting publication. Assert pre-existing incompatible pair and destination inode are preserved. `tests/property/test_portable_cache.py`: deterministic canonical keys, reordered lists and change sensitivity. Extend architecture tests to prove no cache adapter can take the vault writer or permit.

### Acceptance Criteria
Opt-in cache survives explicit Git transfer, supports repeat hits and fail-closed misses, and cannot write canonical data or any mutable runtime artifact.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_portable_cache.py tests/property/test_portable_cache.py tests/architecture`; fresh `kb cache status --json` reports `disabled`; any GC invocation without `--dry-run` is refused.

## Task 11: Verify Git convergence without mutation

### Intent
Make known local divergence actionable without making the program a sync client.

### Implementation Steps
1. Extend `runtime/git_state.py` with a read-only observation using pinned checkout and existing fixed Git executable/environment safeguards. Verify `main`, no in-progress operation, not shallow, and bounded status; count left/right commits for local `HEAD...refs/remotes/origin/main` only when both refs resolve and have a merge base. Capture HEAD/ref before and after inspection; refuse as indeterminate on change. Use fixed ref names, no optional locks or hooks, no external diff, config-driven executable, remote helper, network calls or refresh of remote refs.
2. Compose `application/sync_verify.py` over Git and existing read-only vault/index/audit ports and optional cache status. Output a versioned `SyncVerification` with relation state, known-local comparison caveat, dirty/conflict/in-progress flags, issue counts for UUID/references, local index state and recovery-required/pending proposal counts. No personal paths, URLs, commit messages or contents. `kb sync verify --json` exits 0 only for a complete clean aligned local observation with consistent canonical knowledge; status `ahead`/`behind` and optional cache mismatch are actionable but don't prove loss; any divergence, dirty state, incomplete evidence, integrity/recovery failure or nonaligned state exits 1. Parse misuse exits 2.
3. Document that aligned means aligned to the last locally observed ref; delayed pulls still require explicit user action. Do not make lack of remote connectivity a dependency for local compile or apply. Known divergence is advisory for local reads and hard-stops the recommended cross-device workflow; never invent a distributed lock or change apply authority.

### Required Interfaces and Contracts
`equal`, `ahead`, `behind`, `diverged`, `unknown` are distinct from cleanliness and operation state. Missing/unrelated/shallow/truncated/non-`main` states are `unknown` with reason codes. Neither common UUIDs nor a cache hit establish checkout equivalence or permit transfer. Verify itself changes neither canonical files nor Git metadata.

### Requirement Evidence
Original Request Required 5/6 and HHKR 2/3; `.ai-factory/RULES.md`; approval docs. Test no tracking ref, dirty/unmerged, equal while remote advances unseen, later behind, ahead and actual divergence.

### Error Handling and Logging
`INFO` local relation and count; `WARN` unknown, incomplete or unsafe checkout; `DEBUG` bounded probe duration only. No command stderr, raw refs or credentials in logs.

### Tests
`tests/integration/test_sync_verify.py`: local bare remote path, explicit operator fetch, refs/dirty/unmerged states and nonmutation. Add a process-level denied Git executable test: reject all mutating Git subcommands during `kb` commands and record audit in scratch only.

### Acceptance Criteria
Reports distinguish local observation from remote truth and never fetch/commit/branch/rebase/push.

### Verification
`.venv/bin/python -m pytest -q tests/integration/test_sync_verify.py`; snapshot the raw `.git/index` and refs before and after each product invocation, then compare `git --no-optional-locks status --porcelain=v1` outside the product call. Include a fixture needing a stat refresh and assert the observer itself preserves the index bytes; check inode/size/mtime for the index and ref files to catch same-byte rewrites without relying on the status probe.

## Task 12: Exercise two independent Linux clones

### Intent
Prove the supported workflow and document limits of concurrent approvals.

### Implementation Steps
1. `ci/check-v1-08.sh` uses `mktemp`, isolated HOME/XDG per clone, synthetic fixture copies, and fixed Bash/Python/Git; accepts explicit `KB_BIN` and `KB_PYTHON`. Create two disposable bare `main` remotes (vault and state) and independent non-shared clones using `git clone --no-local`; only harness applies explicit commit, push, fetch or `git merge --ff-only` commands to local paths. No feature branch, worktree, credential or Internet use. Assert original fixture trees untouched.
2. Start aligned; A populates one cache object and operator transfers it, B gets an exact hit. Perform an A rename with unchanged UUID, heading hierarchy and asset edits, and reviewed typed relation. Before B pulls, B shows old local observation; after fetch detects behind; after explicit fast-forward refresh changed material and inspect current grounded citations and relation.
3. Keep a local B approval prepared on pre-pull bytes; attempt after pull and assert refusal without writes. Run separate A/B divergent commits on their respective `main` refs; test reports divergence and B's explicit fast-forward refuses. Recommend serialized devices, update before reviewing, and manually reconcile/rebaseline after conflicting human edits. No automatic merge resolution. Rebuild local stores into fresh XDG and verify identical canonical hashes and logical query evidence. Test cache absent, mismatched asset/version and corrupt payload, with local fallback.

### Required Interfaces and Contracts
No checkout uses another's XDG, proposal, lock, audit, index or live queue. Git tracked state paths are strictly the approved portable object layout; include allowlist and negative leaked-artifact check for both repos (SQLite/WAL, journals, audit logs, configs, models, secrets). Final demo evidence lists counts/digests only; test checks canonical changes exactly match deliberate operator edits plus reviewed apply.

### Requirement Evidence
Original Request HHKR 2/3, Required 5, Additional acceptance. Include exact UUID and citation bytes as private test assertions; emit only aggregate results.

### Error Handling and Logging
`INFO` scenario and last verified phase; `ERROR` wrong relation, unexpected Git mutation, stale-approval acceptance or lost bytes; fail immediately and do not print fixture bodies, diffs or temp roots.

### Tests
`tests/integration/test_two_clone_workflow.py` parametrizes cache enabled/disabled with delayed pull, divergence and no authority propagation. `bash ci/check-v1-08.sh` invokes the scenario on installed CLI too.

### Acceptance Criteria
Test proves clone continuity, local derived rebuilds, explicit transfer, cache invalidation/fallback and no cross-device overwrite.

### Verification
`.venv/bin/python -m pytest -q tests/integration/test_two_clone_workflow.py` and `bash ci/check-v1-08.sh`; passing output distinguishes observed delayed/behind/diverged cases.

## Phase Risks and Mitigations
- Cache poisoning/privacy: strict schemas, bounded guarded reads, no authority and only opt-in reviewed co-owned private repo. Observe symlink, crash and concurrency cases first (TDD).
- Scope: local Git verification and immutable ASCII-path store; no remote client, distributed lock, migration of shared live state, encrypted storage, deletion or Git LFS. License: existing tools only, Git provenance is a Phase 1/5 gate. Demo: two local clones see baseline hit, then asset mismatch and refreshed citation.

## Phase Completion Checklist
- Both clone modes pass and preserve Git/XDG boundaries; shared state contains only allowlisted immutable objects.
- Update manifest after verification.
