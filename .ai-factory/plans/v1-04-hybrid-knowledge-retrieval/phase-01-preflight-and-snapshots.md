# Phase 1: Dependency gates and revision-bound indexing

Plan: [index.md](index.md)
Tasks: 1–2
Depends on: none within bundle; external gates in the index apply

## Objective

Establish a single coherent retrieval view from shipped ingestion and provenance, and define a recoverable, incremental derived index. This phase is conditional; no backend may be enabled until the owner resolves the gates.

## Current-Code Evidence

| Path | Symbols / section | Why it matters |
|---|---|---|
| `docs/v1-01-existing-plan-and-implementation-retrofit.md` | Verified Contracts, Qualified gates | Present; specifies what was real and what qualified evidence was not run. |
| `src/knot_base/application/knowledge_snapshot.py` | `KnowledgeSnapshot`, `load_knowledge_snapshot` | Already validates notes, trees and typed knowledge together; internally holds raw and tree maps, but does not expose them. |
| `src/knot_base/application/structure.py`, `src/knot_base/domain/manifest.py` | `scan_structure`, `StructuralArtifact`, `NodeLocator` | Structural scan exports manifests; avoid a second tree parser or duplicate artifact indexing. |
| `src/knot_base/adapters/structural_store.py`, `src/knot_base/adapters/derived_store.py` | `FileStructuralIndex`, guarded store | The first is keyed by an index revision, not the knowledge revision; reuse guarded storage and locks without treating the revisions as synonymous. |
| `src/knot_base/adapters/knowledge_reader.py` | pinned read session, `read_verified`, `validate_root` | Existing safety and fingerprint comparison points. |
| `docs/adr/0005-dependency-admission.md`, `src/knot_base/runtime/doctor.py` | SQLite prohibition, `NOT_ADOPTED` | Stdlib exposure does not qualify the native SQLite component. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/application/knowledge_snapshot.py`, `src/knot_base/bootstrap.py` | Modify | Expose an explicit retrieval-specific frozen projection over data already verified; add opt-in composition. |
| `src/knot_base/domain/retrieval_index.py`, `src/knot_base/application/retrieval_index.py`, `src/knot_base/ports.py` | Create / extend | Define generation, search units, fingerprints, update delta, and storage-independent read/build seam. |
| `src/knot_base/adapters/retrieval_fts.py` | Create only after SQLite admission | Provide transaction-scoped lexical and structural storage under isolated XDG, with atomic rebuild. |
| `docs/retrieval.md`, `docs/dependencies.md`, `docs/adr/0005-dependency-admission.md` | Create / owner-approved update | Record gated decisions; policy changes by owner and outside this planning command. |
| `tests/integration/test_retrieval_snapshot.py`, `tests/integration/test_retrieval_index.py`, `tests/architecture/test_derived_write_boundary.py` | Create / extend | Prove drift, incrementality and write isolation (security-critical tests first). |

## Task 1: Gate and project an immutable retrieval snapshot

### Intent

Require actual predecessor evidence and bind every indexable item to a single consistent knowledge observation.

### Implementation Steps

1. Stop at preflight until the owner records the v1-03→v1-04 handoff, retrieval/production-index ownership and a policy-compliant FTS5 decision (index blockers B1–B3). Re-run predecessor tests and smoke commands below on existing `main`. Do not qualify a release from a local pass; only an operator-provisioned wheelhouse can exercise the recorded release gate.
2. Add an opt-in retrieval snapshot projection at the successful exit of the pinned `load_knowledge_snapshot` path. Reuse its note bytes, parser outputs and trees, accepted canonical UUID/path/bytes, typed evidence, confirmed relations and observed asset digests; keep existing knowledge API behavior/default memory unchanged. Make the view frozen with immutable mappings/tuples, and populate after final inventory/root validation. Surface separate parser-limit and segmentation-incomplete coverage instead of treating a partial tree as complete. Invalid identity, every side of a duplicate UUID, malformed/oversized inputs and unsafe files are excluded with typed coverage issues; scan-wide drift is a hard error.
3. Convert `KnowledgeSnapshot.revision: ContentHash` once at the boundary using `Revision(snapshot.revision.value)`, as `_graph_for` does. Add a distinct deterministic `generation_id` (SHA-256 over canonical serialization of the snapshot revision, sorted input fingerprints and coverage, parser/tree/segment/tokenizer/index schema versions, and the graph/evidence projection digest). Use identical inventory rules and content hashing for initial and final checks. Namespace local storage by pinned checkout identity; keep paths and digests out of logs. Raw content, verified assets, paths and portable records are the freshness authority.
4. Emit immutable search units with containing node, focal note-byte span, note hash, heading breadcrumb and locator references. Derive from title/note roots, sections' heading lines and existing protected/segmented leaves. Index title, aliases, tags, validated note kind and explicit captions with confirmed locator mappings. Keep attachments and evidence separate from note coordinates.
5. An `Evidence` has exactly one `SourceAnchor` or `NoteAnchor`; do not infer a pairing from a shared claim, relation or ID. Reuse `_validate_evidence_items` status before rendering original bytes. For this plan accept exact-copy `TransformationMap` inputs/outputs only when source and current note evidence both validate, the note anchor is structurally validated, and excerpt hashes match. A `copy` record with no `decision_id` (as in the checked-in fixture) is a portable mapping, not an approval: require exact byte equality and label it as a mapping only. Other transformations, unknown bindings, missing expected asset hashes and stale/historical anchors do not assert current or preserved content. Cap the indexed original excerpt at 4 KiB, retain both locators and use exact original bytes. Unmapped originals stay references outside ranked node results.

### Required Interfaces and Contracts

`RetrievalSnapshot` carries native `Revision`, generation digest, current notes/bytes/tree records, evidence/asset observations, confirmed graph input and coverage. `UnitKey = (NoteId, start_byte, end_byte)` is scoped to the view; validate note hash, node ID and span containment for each hit. Exact title/alias/path-only rows are navigation cues with an actual safe note anchor, not claims that a hidden field occurred in quoted text. If no eligible span, return only a navigation diagnostic, never a fabricated span.

### Requirement Evidence

Original Request → Dependencies, HHKR #1/#8 and required scope #1–2; retrofit → verified read-only boundaries; ADRs 0006–0008. Matrix C1/C2/C7/C9.

### Error Handling and Logging

Reject mixed revision/unsafe roots with typed `STALE_REVISION`/`UNSAFE_PATH`; retain coverage diagnostics for item-specific omissions. INFO `retrieval_snapshot_ready` reports eligible/omitted counts and elapsed time; DEBUG coverage categories. No paths, fingerprints, raw metadata, queries or source bytes on stderr.

### Tests

`tests/integration/test_retrieval_snapshot.py`: original rich- and knowledge-vault inputs. The checked-in `copy` map binds source evidence `30000000-0000-4000-8000-000000000003` to note evidence `30000000-0000-4000-8000-000000000001` with different excerpt hashes: test that both anchors can validate independently but the pair does not qualify for exact-copy projection. Add a positive exact-copy case in scratch data. Cover co-occurring evidence without a mapping, cited asset replaced, missing/duplicate IDs, bytes edited between scans, graph/record drift, incomplete coverage and stable identity under rename. Assert read-only fixture hashes.

### Acceptance Criteria

Only a coherent, explicitly coverage-labeled input reaches indexing; no v1-02 parser or v1-03 graph/provenance logic is duplicated.

### Verification

`git symbolic-ref --short HEAD` → `main`; `bash ci/check-v1-02.sh` and `bash ci/check-v1-03.sh` pass; `.venv/bin/python -m pytest -q tests/unit/test_indexes.py tests/integration/test_knowledge_snapshot.py tests/integration/test_retrieval_snapshot.py tests/architecture/test_retrieval_boundaries.py` passes.

## Task 2: Publish and recover incremental derived generations

### Intent

Make search state local and replaceable while preventing any stale or half-published postings from becoming current.

### Implementation Steps

1. Add storage-independent `RetrievalIndexReader.open(generation_id) -> AbstractContextManager[Result[RetrievalIndexView]]` and `RetrievalIndexBuilder.refresh(snapshot, rebuild=False) -> Result[IndexBuildSummary]`; close the connection and release the publication lock on every exit. Compose writers only for `kb index build`. In the approved FTS5 branch, use `PRAGMA user_version`, metadata singleton `(generation, backend_manifest_digest)`, per-note fingerprints, regular unit rows and rowid-matched FTS rows for title/aliases/path/metadata/headings/body/caption. Maintain the regular rows, both Task 3 FTS projections and their deletions by rowid in the same transaction. Keep structural parent/ordinal and field provenance in regular rows; reuse the v1-03 graph.
2. Under the guarded XDG checkout lock, compare per-note fingerprints and unit input keys. Reuse unaffected units; change path postings for moves, replace changed span/node/field/asset dependencies, invalidate affected vectors by Task 7 key changes, drop removed and newly conflicted IDs, and rebuild derived graph when approved record digest changes. Reuse unchanged embedding inputs when a metadata-only or rename update does not change their key. Never trust file mtimes or Git diff alone for equality. Recheck the pinned source observation immediately before publication; concurrent pulls cause `STALE_REVISION`, not retries against mixed bytes.
3. Do not use `DerivedStore.lock` for database publication: its exclusive-create marker is not a shared lock and remains after process death. Under the qualified SQL edge, use a stable, guarded lock inode created only by build; use descriptor-owned Linux `flock` shared for readers and exclusive for writers, never unlink it, and acquire it before opening SQLite. Search on a missing lock/index returns `NOT_FOUND` without creating either. Bound lock/SQLite contention to a 250 ms wait and at most two retries, then return `BUSY`. Open reader connections with `mode=ro`, hold the shared lock and read transaction through final generation and live-observation checks; reject a hot journal without recovery (`RECOVERY_REQUIRED`). Use rollback-journal mode, `BEGIN IMMEDIATE`, full durability, no extension loading, fixed SQL and `trusted_schema=OFF` on the qualified runtime.
4. On obsolete schema or corruption, explicit build prepares a sibling temporary database while holding the exclusive lock, checks SQLite and FTS integrity/parity, revalidates the source observation, fsyncs the closed database, replaces the live file and fsyncs the directory. Do not publish rebuilt data over a stale vault observation. Under the exclusive lock, only build may reconcile a hot rollback journal via SQLite; if that cannot recover, rebuild and isolate known obsolete derived sidecars before publishing the replacement. A reader never deletes or rewrites a journal or temp file and refuses an unreconciled store.
5. Use guarded private directory/file modes 0700/0600 with the same-user trust boundary; reject symlinks, hardlinks, special files and unexpected derived filenames. The SQL edge receives a checked XDG capability, never a vault path. If the approved runtime cannot meet these guarantees, stop. Limit to 100,000 units and 512 MiB database; report capacity failures without advancing generation.

### Required Interfaces and Contracts

`IndexBuildSummary` exposes added/updated/removed/unchanged units and coverage; CAS-style generation publication never exposes incomplete units. Schema, tokenizer and storage versions are explicit, independent of package version. SQLite remains a conditional adapter only; the release profile remains no-SQLite until replacement qualification and CI capabilities are approved.

### Requirement Evidence

Original Request → HHKR #1/#8 and required scope #1/#8; `RULES.md` and `docs/dependencies.md` → SQLite blocker, XDG-only. Matrix C2/C7.

### Error Handling and Logging

INFO `retrieval_index_published` for counts/timing; WARN `retrieval_index_unavailable` for stale, busy or corrupt; never include SQL, database paths, notes or filesystem errors verbatim. Roll back on disk full and invalid writes.

### Tests

`tests/integration/test_retrieval_index.py`: no-op, local pull/rename/edit/delete, stale/corrupt state, fresh rebuild parity, lock retry and killed writer; next build must acquire the same lock inode and recover while search makes no writes. Test a reader held open during rebuild, fault before replace, disk-full rollback, and missing-lock/index no-write behavior. `tests/architecture/test_derived_write_boundary.py`: restrict the admitted SQL edge and verify no vault path or capability can flow to it.

### Acceptance Criteria

Unchanged searchable units are reused, edited dependencies are invalidated, and old generations cannot masquerade as current. Confirm logical parity of full and incremental rebuilds and immutable vault bytes.

### Verification

After B1–B3 clear: `.venv/bin/python -m pytest -q tests/integration/test_retrieval_snapshot.py tests/integration/test_retrieval_index.py tests/architecture/test_derived_write_boundary.py` — gates pass using approved backend. On unqualified profile, assert FTS5 `NOT_ADOPTED` and do not run SQL cases as passed.

## Phase Risks and Mitigations

- SQLite conflicts with the license rule: no imports, binaries, optional installs or policy edits before owner decision and qualification.
- Cross-revision joins and SQL partial failures can hide drift: freeze a coherent snapshot, use revision-bound transactions and verify before publication and response.
- Bounded guarded scans may still dominate run time; measure refresh and query separately before changing reader design.

## Phase Completion Checklist

- Owner gates and local Linux tests are recorded with separate qualification status.
- Verified Tasks 1–2 are marked only in `index.md`.
