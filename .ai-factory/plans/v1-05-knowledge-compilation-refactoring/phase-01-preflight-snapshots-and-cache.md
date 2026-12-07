# Phase 1: Preflight, snapshots and cache

Plan: [index.md](index.md)  
Tasks: 1–3  
Depends on: v1-01 through v1-04 local contracts and gates

## Objective

Verify consumed APIs on `main`; freeze exact selected input and assets; make checkpoints reusable without granting canonical write access.

## Current-Code Evidence

| Path | Existing symbols / evidence | Use |
|---|---|---|
| `docs/v1-01-existing-plan-and-implementation-retrofit.md` | Conditional pass, verified contracts, qualified gates | Compare against current code; its old ownership and FTS5 notes are historical. |
| `src/knot_base/domain/identity.py`, `domain/structure.py` | `NoteId`, `SourceId`, `ContentHash`, `VaultRelativePath`, `DocumentTree`, `SourceSpan`, `AssetHash` | Keep identity namespaces separate; use half-open byte spans. |
| `src/knot_base/domain/sources.py`, `adapters/source_store.py`, `adapters/markdown_parser.py` | `SourceManifest`, `ImportedSource`, `ImportCoverage`, `SourceStructureManifest`, `LocalSourceStore` | Reuse staged bytes and conversion lineage; do not parse new formats. |
| `src/knot_base/application/retrieval_snapshot.py`, `application/knowledge_snapshot.py` | `RetrievalSnapshot.raw/tree/source_raw`, `build_retrieval_snapshot`, `KnowledgeSnapshot` | Use the same frozen view as retrieval; retain coverage limits. |
| `src/knot_base/adapters/derived_store.py`, `ports.py`, `bootstrap.py` | `DerivedStore`, `DerivedArtifactStore`, `compose_derived_store`, `compose_data_store` | All new persistence via owner-private XDG stores with safe keys and atomic writes. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/compilation.py`, `application/compiler_snapshot.py` | create | Typed request, budgets, frozen inputs and original byte accounting. |
| `src/knot_base/adapters/source_store.py` | modify | Bounded read-by-ID through existing staged manifest keys; existing stage/read API stays compatible. |
| `src/knot_base/application/compiler_cache.py`, `adapters/derived_store.py`, `ports.py` | create / modify | Compiler blobs, UUID ledger and checkpoints; add guarded read-only access and a crash-releasing advisory lock seam without changing existing callers. |
| `tests/architecture/test_retrieval_boundaries.py`, `tests/architecture/test_write_boundary.py` | modify | Extend architecture checks to compiler paths and prohibit direct canonical writes. |
| `tests/unit/test_compiler_snapshot.py`, `tests/unit/test_compiler_cache.py` | create | Test exact bytes, invalidation, concurrency and recovery. |

## Task 1: Verify predecessor contracts

### Intent
Stop before source edits if the implementation revision does not provide the validated baseline.

### Implementation Steps
1. Confirm `main`. Read the four predecessor `index.md` files, the retrofit and both recorded handoffs named in this plan's index. Record the current revision and evidence in the implementation task notes.
2. Check actual guarded read/identity and approval contracts; parser bytes, structural spans, source import coverage and asset diagnostics; entity resolution, evidence and confirmed graph; retrieval generations and L0/L1 grounding. Use the reproducible commands below. Confirm that the current doctor and ADR 0009 cover the existing official FTS5 runtime.
3. Classify each predecessor `PASS`, `BLOCKED` or `NOT RUN` (qualification only). Missing, violated or failed consumed local contracts stop Tasks 2–12 at design; send repairs to the owning plan. Optional dense inference, candidate benchmarks and the operator wheelhouse are separate gates; do not reimplement them or require them for local compilation.

### Required Interfaces and Contracts
The compiler may read but cannot receive a gateway, verifier, permit, applier, writable vault handle or arbitrary filesystem API. Reuse `Result`, and fail closed on ambiguous/duplicate or invalid canonical note IDs.

### Requirement Evidence
Original Request → Preflight, Dependencies and HHKR Ownership; retrofit → Verified Contracts; ADR 0003/0004/0009; index combinations C1–C7.

### Error Handling and Logging
No runtime logging change. Record command outcome and stable failing check only; no live-vault data in evidence.

### Tests
Run `.venv/bin/python -m pytest -q --basetemp=/tmp/opencode/kb-v105-impl-preflight` and `bash ci/check-v1-02.sh`, `bash ci/check-v1-03.sh`, `bash ci/check-v1-04.sh`; expected pass with the two documented release-only skips in the developer environment. Confirm `kb doctor --json` reports FTS5 available on the baseline interpreter.

### Acceptance Criteria
The existing audited interfaces, representative fixtures and offline demos pass at the implementation revision, or a specific predecessor and failing gate are named and implementation stops.

### Verification
`git branch --show-current`; `.venv/bin/python -m ruff check src tests tools`; `.venv/bin/python -m ruff format --check src tests tools`; `.venv/bin/python -m mypy`. Expected: `main` and clean gates. Use fresh scratch XDG paths for CLI verification.

## Task 2: Freeze compiler inputs

### Intent
Bind every subsequent decision to exact immutable inputs while preserving all information about unsupported content.

### Implementation Steps
1. Introduce `CompilationInput` as the tagged union `ExistingArticle(NoteId, IdentityMode)` / `StagedSource(SourceId)`; `IdentityMode = continue | archive`. Define `CompilationLimits`, `CompilationSnapshot`, `FrozenElement`, `AssetExpectation` and `SnapshotKey` in `domain/compilation.py`. Introduce the use-case-specific request instead of changing the source-only `records.CompileRequest` or claiming the existing `KnowledgeCompiler` port can already perform article refactors.
2. Add `freeze_inputs(request, view, guarded_reads) -> Result[CompilationSnapshot]` in `application/compiler_snapshot.py`. For existing articles use exact `RetrievalSnapshot.raw/tree` and v1-02 IR for block and inline elements. Match structural nodes by owning UUID and containing span, choosing the most specific unique match. Preserve frontmatter, heading, footnote, opaque and gap intervals explicitly. Do not turn a `StructuralNodeId` into a canonical UUID. Capture observed original hash, revision, checkout identity, Git HEAD and applicable policy digest from the same view/read context; recheck root/HEAD and touched hashes at draft publication.
3. For a staged source add `LocalSourceStore.read_by_id(source_id, limit) -> Result[tuple[SourceRef, bytes]]` in `src/knot_base/adapters/source_store.py`. Parse the exact `src-<sha256>-<media slug>` form and read `sources/meta/<sha256>-<slug>` (4 KiB maximum); validate the declared schema version, canonical ID, hash, media and size against the requested ID and limit. Derive `sources/blobs/<sha256>` internally and delegate to `read`. The import CLI's structural manifest is a summary, not a raw-byte or mapping source. Rerun existing `ImporterRegistry.import_source` on verified bytes. Reuse `ImportCoverage`/`ImportMapping` for original offsets; HTML mappings can point at the whole converted output and `ImportedSource` does not expose converted bytes. HTML without precise proof is diagnostic-only; PDF/DOCX remain unavailable. In `TextImporter` the IR is intentionally literal, so tag it for literal rendering in Task 7. Keep source IDs separate from note IDs and do not invent a structural node for an external span.
4. Staged sources have no original directory in `SourceManifest`. For staged Markdown accept a local attachment only if its explicit path resolves to an exact safe vault-relative inventory path; no basename lookup, working-directory search, absolute path, `..`, fallback import-directory read or remote fetch. Otherwise record an unresolved expectation. For canonical notes use the existing link/asset resolver with the actual containing note path. Hash referenced assets with guarded reads. Keep the canonical note and exact original distinct; freezing is read-only and Task 3/9 own persistence. Include parse/import versions, hashes and coverage in snapshot keys. An opaque attachment with verified bytes remains semantically unverified.

### Required Interfaces and Contracts
`FrozenElement` contains source identity, optional structural node, original `SourceSpan`/raw-range, block or nested element kind, ordinal and SHA-256. The top-level original byte partition is complete and nonoverlapping; nested anchors add granularity without changing totals. `CompilationSnapshot` contains one subject and frozen references, not a copy of every note passed to a model. Apply the smaller of inherited limits and v1-05 caps: 2 MiB subject, 4096 primary elements, 64 assets and 32 MiB total verified assets; reject over-limit work before expensive calls. Do not truncate individual protected blocks. Existing note input requires a unique UUID and usable tree; no ID migration in this use case.

### Requirement Evidence
Original Request → HHKR 2–4, Required Scope 3–4/7/9; ADR 0002/0007; index C1–C3/C6.

### Error Handling and Logging
Use `NOT_FOUND`, `INVALID_ARGUMENT`, `IDENTITY_CONFLICT`, `STALE_REVISION`, `UNAVAILABLE` and structured compiler diagnostic codes for unsupported coverage. DEBUG `compiler.snapshot` with counts, sizes and coverage state; WARN with stable codes only. Never log names, digests of sensitive data, bytes, paths or exceptions.

### Tests
Use `tests/fixtures/rich-vault` and `tests/fixtures/expected/atlas.manifest.json` for existing-parser/CRLF alignment; generate malformed or stale copies in pytest scratch. Cover HTML converted spans, missing/opaque attachments, staged Markdown with an exact vault attachment versus basename-only/escaping/remote references, manifest tampering, cap failure and Unicode span conservation with Hypothesis using the repo profile.

### Acceptance Criteria
Untampered snapshots reproduce exact bytes and every source interval is accounted for or explicitly unresolved; a stale/missing unsafe input has no valid draft.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_compiler_snapshot.py tests/architecture/test_retrieval_boundaries.py`; expected: all pass, no writer capability or network use.

## Task 3: Store resumable checkpoints

### Intent
Reuse unchanged work, allocate fresh UUIDv4 once per new logical target, and prevent incomplete or stale artifacts from becoming readable drafts.

### Implementation Steps
1. Split a read-only derived store protocol (`read_json`, `read_bytes`) from `DerivedArtifactStore` in `ports.py`; keep the existing writer protocol's methods compatible. Add an existing-root reader in `adapters/derived_store.py` that reuses guarded descriptor-relative reads without running `_ensure_root`, mkdir, chmod or acquiring a creating lock. Require an existing real owner-private root for lookup; absent data is a miss, unsafe data fails closed. Wire `LocalSourceStore.read_by_id` and `read` against the reader without handing the compiler a write method for source storage. In `application/compiler_cache.py` use the derived writer only for staging. Under a checkout-scoped namespace use XDG cache for `compiler/stage/<key>` and XDG data for `compiler/blob/<sha256>` and `compiler/draft/<key>`. Validate key components before I/O. No raw writes outside the existing adapter.
2. Compute keys over canonical JSON (sorted keys, deterministic arrays, UTF-8, no nonfinite values). Key segmentation by exact input element/subtree, relevant assets, settings and parser/compiler versions; key enrichment by current, revalidated cited inputs/context plus prompt/schema/model/endpoint fingerprint and budgets. Do cheap lookup on the selected subject against the new retrieval generation after edits before deciding a stage can be reused. Final drafting always binds current generation/revision/HEAD, policy, complete coverage and blob digests. Do not persist secrets, raw prompts, transient failures or half-decoded model output.
3. Add a compiler-specific store protocol exposing a crash-releasing advisory lock in `ports.py`; implement it in `DerivedStore` using a guarded, stable owner-private lock inode and nonblocking Linux `flock`, modeled on `FtsRetrievalIndex._lock`. Do not unlink the held inode or change the existing create/unlink lock. Under this subject lock persist logical slot → fresh UUIDv4 and one stable `ProposalId`; scope slots by checkout, selected note/staged source ID, normalized concept and role. Reuse allocations on resume after collision checks. Implement checked content-addressed blob writes and an atomic pointer write primitive; accept only identical bytes when the blob key already exists, and never silently replace corrupt data. Typed envelope/version allocation, committed-head traversal and publication recovery are Task 9 work; this task tests the primitives without importing that codec.
4. Bound cache access to per-key reads; cap one run at 64 topic groups including unprocessed diagnostics, cap per-run staged data at 64 MiB, and make a missing/invalid cache object a miss only for rebuildable checkpoints. A missing/changed blob of a published draft invalidates that draft and requires explicit rebuild; never silently alter the bytes associated with its version.

### Required Interfaces and Contracts
`stage_key(...) -> ContentHash`, `load_checkpoint(key) -> Result[Checkpoint | None]` and the locked allocation/blob/pointer primitives are new application seams. After cancellation validated checkpoints remain resumable. Do not declare cache equality across different endpoint/model revisions or evidence payloads; keep cache-hit status out of the deterministic draft digest. The pointer primitive may report I/O failure after replacement; the caller must not assume the old pointer still exists.

### Requirement Evidence
Original Request → HHKR 6 and incremental acceptance; Required Scope 8; index C1/C4–C7.

### Error Handling and Logging
Use `CANCELLED` as a compiler diagnostic if not an existing domain error code; project it through the documented CLI status. Lock/unsafe-path/write failure stops publication. DEBUG `compiler.cache` stage, hit/miss, counts, elapsed bucket; WARN corrupt/stale code only.

### Tests
`tests/unit/test_compiler_cache.py`: race yields one UUID allocation per slot; single protected block edits invalidate dependent keys; unrelated generation changes permit reuse after regrounding. Exercise an existing read-only root, absent root, unsafe mode and symlink; verify neither reads nor failure paths create/chmod anything. Simulate failures before and after rename with an adapter seam and use the real `DerivedStore` in scratch. Task 9 tests version visibility.

### Acceptance Criteria
Inputs with the same validated dependencies yield the same reusable keys and UUID allocations. The storage primitives never expose truncated data and provide Task 9 enough information to recover an uncertain pointer publication.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_compiler_cache.py tests/architecture/test_write_boundary.py`; expected: all pass.

## Phase Risks and Mitigations

- Mixed snapshots: verify original hashes/revision against the same checkout at capture and publication. Keep archive and canonical IDs independent of paths.
- Cache overgrowth: cap work and use per-key reads/locks; keep disposable checkpoints distinct from draft data. No new runtime component to license; use current dependency lock and accepted FTS5 runtime only.

## Phase Completion Checklist

- Tasks 1–3 satisfy acceptance; Linux verification commands pass.
- Update only the matching task checkboxes in `index.md` after verification.
