# Phase 4: Links, assets and identity

Plan: [index.md](index.md)
Tasks: 13–15
Depends on: Phase 1 / Tasks 2–4; Phase 3 / Task 12; Phase 2 / Tasks 6–9

## Objective

Resolve Obsidian links and embeds against the inventory without fetching or assuming
unique basenames, report asset ownership and broken targets, and classify note identity
into actionable findings plus inert, reviewable UUID migration drafts. Nothing is applied.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/domain/identity.py` | `NoteId`, `VaultRelativePath`, `ContentHash` | Canonical UUIDv4 validation; relative path safety; draft base digests. |
| `src/knot_base/domain/diagnostics.py` | `Diagnostic`, `DiagnosticBag` | All findings use stable codes and exact spans. |
| `src/knot_base/domain/vault.py` | `InventoryEntry`, `VaultInventory`, `inventory_digest` | Link/asset/identity inputs and draft base revision. |
| `src/knot_base/domain/markdown.py` | `MarkdownDocument`, `HeadingRecord`, `InlineRef`, `WikilinkTarget` | Parsed links, headings and block anchors. |
| `src/knot_base/domain/frontmatter_edit.py` | `locate_id_property` | Exact `id` property span for drafts; no re-serialization. |
| `src/knot_base/ports.py` | `DerivedArtifactStore` | Application persists drafts through the port; no adapter import. |
| `src/knot_base/adapters/derived_store.py` | `DerivedStore`, `CacheKey` | Persist drafts under XDG data; the only writer. |
| `src/knot_base/ports.py` | `KnowledgeRepository.resolve`, `LinkQuery` | Existing cross-note link seam; v1-02 resolution is read-only and does not implement graph edges. |
| `tests/fixtures/vault/Atlas.md` | `[[Topics/Measurements#Calibration|...]]`, `![[assets/specimen.png]]`, `[[Broken Target]]` | Exact-path, anchored, embedded and broken link cases. |
| `tests/fixtures/vault/Topics/Measurements.md` | `[[Atlas#^atlas-anchor]]`, `[[Broken Target]]` | Block reference and broken link cases. |
| `tests/fixtures/legacy/*.md` | DuplicateA/B, MissingId, NonUuid | Identity classification fixtures. |
| `docs/vault-format.md` | UUID/migration and `.knowledge` ownership | Drafts must not become canonical writes. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/links.py` | create | Link target kinds, resolution report, asset ownership values. |
| `src/knot_base/domain/identity_report.py` | create | Identity findings, draft records, alias/remap values, classification rules. |
| `src/knot_base/application/links_report.py` | create | Orchestrate resolution over inventory + parsed notes. |
| `src/knot_base/application/identity_plan.py` | create | Classify identities and build/persist inert drafts through `DerivedStore`. |
| `src/knot_base/bootstrap.py` | modify | Compose read-only reporting and a guarded XDG data capability for explicit draft persistence. |
| `tests/unit/test_link_resolution.py` | create | Path/anchor/ambiguity/security cases. |
| `tests/unit/test_asset_ownership.py` | create | Referenced/missing/orphan assets and sorted hashes. |
| `tests/unit/test_identity_findings.py` | create | Valid/missing/invalid/duplicate/malformed classification. |
| `tests/unit/test_identity_drafts.py` | create | Deterministic/idempotent drafts, no apply, XDG-only writes. |
| `tests/integration/test_identity_drafts_cli.py` | create | Draft persistence under XDG and vault immutability (CLI in Task 22). |

## Task 13: Resolve wikilinks embeds and anchors

### Intent

Resolve the IR's inline references against the inventory using Obsidian's path rules,
reject unsafe targets, and report ambiguity and missing anchors without guessing.

### Implementation Steps

1. Create `src/knot_base/domain/links.py`:
   - `LINK_SCHEMA_VERSION = 1`.
   - `LinkTargetKind = Literal["note", "attachment", "unresolved", "ambiguous", "external", "source", "self"]`
   - `ResolutionMethod = Literal["same_note", "exact_vault_path", "exact_relative_path",
     "basename_unique", "external_scheme", "source_namespace", "none"]`
   - `AnchorStatus = Literal["none", "resolved", "missing", "unverified"]`
   - `LinkContext(by_path: tuple[tuple[VaultRelativePath, InventoryEntry], ...],
     by_basename: tuple[tuple[str, tuple[VaultRelativePath, ...]], ...],
     documents: tuple[tuple[VaultRelativePath, MarkdownDocument], ...])`.
   - `ResolvedLink(source_path, ref_span, requested_target, target_kind, target_path,
     target_note_id, method, anchor_status, block_status, is_embed, diagnostics)`.
   - `LinkResolutionReport(resolved, diagnostics)`; resolved sorted by
     `(source_path, ref_span.start_byte)`.
   - `build_link_context(inventory, documents) -> LinkContext` with sorted tuples for
     deterministic lookup; basename index includes `.md` and attachments by full name and
     stem (stem only for notes).
   - `resolve_links(context, identity_by_path: tuple[tuple[VaultRelativePath, NoteId], ...])
     -> LinkResolutionReport`.
2. Resolution algorithm (fixed order, no filesystem access):
    - Classify recognized schemes as inert before validating local path segments.
      For local paths reject NUL, backslashes, absolute paths, and any traversal
      outside root. Resolve explicit `./` and `../` against the source parent using
      lexical segments only. Validate the resulting candidate as `VaultRelativePath`;
      never fall back to a basename after an explicit relative path fails.
    - For bare shortest paths, match full path suffixes when supplied, then basenames
      only for single-component targets. Multiple matches remain ambiguous. Use the
      inventory's entry kind for eligible exact matches, including extensionless assets.
   - Empty path part → kind `self`, method `same_note`; validate the anchor in the source
     document.
   - Strip a URL fragment `#heading`/`#^block` before path resolution; keep the original
     in `requested_target`.
   - External schemes `http`, `https`, `mailto`, `obsidian`, `ftp`, `file` → kind
     `external`, `method="external_scheme"`; never fetch. `source:` → kind `source`,
     `method="source_namespace"` with diagnostic `source_link_unresolved_until_v1_03`
     (info); v1-03 owns source resolution.
   - Candidate kinds: an embed of a `.md` target is a note transclusion (kind `note`,
     `is_embed=True`, diagnostic `transclusion_not_expanded` info); an embed/link whose
     target extension is in the attachment map is `attachment`; otherwise `note`.
    - For non-explicit relative syntax, try exact vault-relative path, then exact
      source-relative path, then shortest-path suffix lookup; also try the `.md`
      suffix for note targets without one. Explicit `./` and `../` use only the
      validated source-relative candidate. No symlink/special entry can resolve.
   - If no exact match but a case-insensitive path/basename match exists, emit
     `case_mismatch_link` (warning) and return `unresolved`; Linux paths are
     case-sensitive and are not auto-corrected.
   - If more than one basename candidate exists, emit `ambiguous_link` (warning) with
     `subject_ref` equal to the target string and candidate count encoded in a bounded
     diagnostic field; return `ambiguous`.
   - Missing target → `missing_link_target` (warning), kind `unresolved`.
   - Anchor validation for resolved notes when the target document is present in
     `context.documents`: accept exact decoded heading text, GitHub slug computed by the
     scanner, or `#^block_id` against `block_anchors`. Missing anchor →
     `unresolved_heading_anchor` / `unresolved_block_anchor` (warning) and
     `anchor_status="missing"`; target still resolves. If the target document is not in
     context (not parsed), `anchor_status="unverified"`.
   - Attachments: missing file → `missing_attachment` (warning); an embed target that is
     a directory/symlink/special is unresolved.
3. Add `tests/unit/test_link_resolution.py`:
   - exact vault path, relative path and unique basename all resolve with the right
     `method`;
   - duplicate basenames produce `ambiguous_link`; a link with an explicit path still
     resolves;
   - case-mismatch (`atlas.md` vs `Atlas.md`) is reported, not resolved;
    - explicit relative links within the vault resolve; absolute, escaping parent,
      backslash, NUL and oversized targets are `unsafe_link_target`;
   - `#Calibration`, the GitHub slug, `#^atlas-anchor` resolve; unknown heading/block emit
     the right warning and keep the note target;
   - `![[assets/specimen.png]]` is an attachment; `![[Atlas]]` is a note transclusion with
     an info diagnostic; `[[Broken Target]]` is missing;
   - `source:` and `https://` links are classified external/source and never read;
   - self-links and links from nested directories resolve correctly;
   - diagnostics are sorted and bounded; no link target enters logs.

### Required Interfaces and Contracts

- Resolution is read-only and path-based. It never opens a link target, follows a
  transclusion, fetches a URL or traverses outside the inventory.
- The basename index is not assumed unique; ambiguity is a first-class outcome.
- `target_note_id` is filled only from the caller-supplied identity map; Task 15 owns
  UUID classification.

### Requirement Evidence

- Original Request Required scope 3 (relative/shortest-path/wikilink/embed validation) and
  Acceptance criteria 2.
- `docs/threat-model.md` T2 (traversal/symlink), T10 (no network).

### Error Handling and Logging

- Unsafe/missing/ambiguous targets are diagnostics, not exceptions; the note remains
  parsed. No absolute path, decoded target or source line is logged.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_link_resolution.py`
- `.venv/bin/python -m mypy src/knot_base/domain/links.py`

### Acceptance Criteria

- The fixture vault resolves the anchored cross-note link and the image embed, reports
  both broken targets, and rejects every traversal-shaped target without I/O.
- Duplicate basenames are never silently chosen.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_link_resolution.py`
- Expected: all pass; no file is opened by the resolver.

## Task 14: Report asset ownership and vault link diagnostics

### Intent

Connect resolved links to the inventory so attachments have owner notes and hashes,
orphans/missing files are visible, and structural manifests can carry sorted `AssetHash`
values for invalidation.

### Implementation Steps

1. Extend `src/knot_base/domain/links.py`:
   - `AssetReference(asset_path, owner_path, ref_span, is_embed, resolved)`.
   - `AssetOwnership(references, orphan_attachments, missing_attachments,
     duplicate_basenames)` sorted deterministically.
   - `build_asset_ownership(inventory, report) -> AssetOwnership`: only `attachment`
     inventory entries participate; `metadata`/`original` entries are excluded from
     orphan reporting; a referenced asset may have multiple owners.
   - `asset_hashes_for_owners(inventory, ownership, owner_paths) -> tuple[AssetHash, ...]`
     returning sorted unique `AssetHash(VaultRelativePath, ContentHash)` for resolved
     attachments with a known hash; missing/unhashable assets are skipped with
     diagnostics.
2. Create `src/knot_base/application/links_report.py`:
   - `build_links_report(inventory, documents, identity_by_path) ->
     LinkReport(resolution, ownership, diagnostics)`.
   - Add summary counts used by the CLI: `resolved`, `broken`, `ambiguous`,
     `case_mismatch`, `orphan_assets`, `missing_assets`, `duplicate_basenames`.
   - Do not parse unparsed notes; their links are out of scope until Task 19.
3. Add `tests/unit/test_asset_ownership.py`:
   - one image referenced by two notes yields two references and one asset hash per owner
     manifest;
   - an unreferenced attachment is orphan; `.knowledge/originals/...` is not orphan;
   - a missing image is `missing_attachment` and has no hash;
   - duplicate basenames are reported even when unlinked;
   - asset hashes are sorted, unique per owner and omit unhashable assets;
   - no absolute path appears in report payloads.
4. Add an integration assertion in `tests/integration/test_vault_inspect_cli.py`
   (Task 4 file) once the CLI exposes the report in Task 22; until then unit-test the
   application function directly.

### Required Interfaces and Contracts

- Asset ownership is derived from parsed references only; no directory heuristics are
  used to assign owners.
- `AssetHash` values feed `IndexFingerprint` and manifest invalidation. A changed
  attachment invalidates only notes that reference it (Task 19).
- A missing asset is reported, never replaced or created.

### Requirement Evidence

- Original Request Required scope 1 (attachment ownership, duplicate filenames) and 5
  (in-image/table preservation, content hashes reflect assets).
- HHKR scope 5 (image attachment hashes in the manifest).

### Error Handling and Logging

- Missing/orphan assets are diagnostics; unreadable hashes are skipped with `hash_failed`.
  No absolute asset path or source bytes are logged.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_asset_ownership.py tests/unit/test_link_resolution.py`

### Acceptance Criteria

- The fixture vault reports `assets/specimen.png` owned by `Atlas.md`, no orphan for
  `.knowledge` originals, and sorted hash tuples for manifests.
- Missing and duplicate assets are visible with exact references.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_asset_ownership.py`
- Expected: all pass; the fixture vault hash manifest is unchanged.

## Task 15: Classify note identity and emit migration drafts

### Intent

Produce a deterministic identity report and inert UUIDv4 migration drafts that a human
can review later. No canonical note, frontmatter or Git state is modified.

### Implementation Steps

1. Create `src/knot_base/domain/identity_report.py`:
   - `IDENTITY_REPORT_SCHEMA_VERSION = 1`, `IDENTITY_DRAFT_SCHEMA_VERSION = 1`.
   - `IdentityStatus = Literal["valid", "missing", "duplicate", "invalid_format",
      "malformed_frontmatter", "unexamined"]`.
   - `IdentityFinding(path, status, raw_id, note_id, duplicate_group, id_span,
     keep_existing)`; exactly one `note_id` for `valid`; `duplicate_group` for duplicates;
     `keep_existing=True` only for the deterministic duplicate keeper (smallest
     `path.value` in code-point order).
   - `UuidMigrationDraft(draft_id, path, operation, current_id_raw, proposed_note_id,
      id_span, frontmatter_span, insertion_offset, base_note_hash, base_inventory_digest,
      base_git_head)`:
     `operation` is `add_id` or `replace_id`; `draft_id` = SHA-256 over
     `(path, operation, current_id_raw, base_inventory_digest)` so it does not depend on
     the generated UUID. `no_apply=True` is asserted by the draft set, not stored per
     draft.
   - `IdentityDraftSet(schema_version, inventory_digest, base_git_head, findings, drafts,
     no_apply=True)`; `__post_init__` requires `no_apply is True`, sorted findings/drafts,
     unique draft ids and a 64-hex inventory digest.
   - `UuidFactory(Protocol)` with `new() -> uuid.UUID`; application uses this domain
     protocol, not `knot_base.diagnostics.IdFactory` (which an application module may not
     import). The CLI injects `SystemIdFactory`, which satisfies the shape.
   - `classify_identities(inventory, frontmatter_by_path) -> IdentityReport`:
      only `note` entries; missing parse evidence (unreadable, oversized or failed) →
      `unexamined`; proven absent frontmatter or absent `id` key → `missing`;
      `status="unparseable"`, `too_large`, or an existing null/non-scalar `id` →
      `malformed_frontmatter` with no draft; invalid scalar
     lowercase UUIDv4 → `invalid_format`; valid unique → `valid`; equal valid ids →
     `duplicate` for every member.
   - `plan_identity_drafts(report, inventory_digest, base_git_head, id_factory: UuidFactory)
     -> IdentityDraftSet`: for missing/invalid → `add_id`/`replace_id` with a fresh
      UUIDv4 that is unique against existing and already proposed IDs; for duplicates →
      keep the smallest path, emit `replace_id` for every other
     member; malformed frontmatter gets a finding but **no draft** (manual repair).
   - `IdentityAlias(path, previous_raw_id, new_note_id)` values are included in the
     future ChangeSet by v1-05; v1-02 only records `current_id_raw` and `proposed_note_id`
     in the draft.
2. Create `src/knot_base/application/identity_plan.py`:
    - `build_identity_plan(inventory, frontmatter_by_path, *, id_factory) ->
      Result[IdentityDraftSet]` computes findings and proposed UUIDs in memory.
      Keep guarded publication as a separate application step in Task 20.
    - Treat duplicate keepers as duplicate until reviewed application. Report
      uniqueness as unverified when the inventory is incomplete or any note's ID is
      unexamined; do not mint drafts or assert unique tree ownership from that base.
    - Task 15 builds the pure report and candidate set. Task 20 wires publication
      after validating the current checkout, inventory and Git observation; cache keys
      bind the checkout, rules, Git state and inventory digest. Use a strict decoder
      and a serialized lookup-or-publish so concurrent runs reuse the first valid
      committed UUID choices. Dry runs may generate new candidates and never publish.
    - Publication writes only the draft set JSON (sorted keys, no timestamps,
      `no_apply: true`) when explicitly requested.
   - Never import `ChangeApplier`, `ChangeSet`, `ApplyPermit` or `ApprovalGateway`.
3. Add `tests/unit/test_identity_findings.py`:
   - valid unique UUIDv4 → `valid`;
   - missing frontmatter/id → `missing`;
   - `note-alpha`, uppercase UUID, wrong version/variant → `invalid_format`;
   - unparseable/oversized frontmatter → `malformed_frontmatter` and no draft;
   - duplicate ids across two fixtures → both `duplicate`; keeper is the smaller path;
   - duplicate grouping is stable across input order;
   - non-note entries are ignored.
4. Add `tests/unit/test_identity_drafts.py`:
   - missing/invalid/duplicate losers get drafts; duplicate keeper does not;
   - malformed frontmatter gets no draft;
   - deterministic `UuidFactory` yields stable proposed UUIDs across runs with the same
     inventory digest;
    - persistence tests with Task 20: same validated base reuses a committed set;
      equal bytes with a different checkout or HEAD cannot reuse it; concurrent
      publishers converge. Default dry-run leaves XDG untouched.
   - `draft_id` excludes the generated UUID and is stable;
   - `id_span` slices equal the original frontmatter value bytes;
   - draft JSON contains `no_apply: true`, no absolute path, no timestamp;
   - the vault fixture hashes are unchanged after generating drafts.
5. Keep Task 15's verification in memory. Add persisted-application cases in Task 20
   and exercise actual CLI persistence in Task 22 with a temporary XDG data root.
   Verify that no `.md` file, Git ref or index file changed.

### Required Interfaces and Contracts

- Drafts are proposals, not ChangeSets. v1-02 has no apply path; v1-05 owns reviewed
  application per the roadmap (see Requirements Reconciliation).
- Valid UUIDv4 values are never changed. Duplicate resolution keeps one existing id and
  proposes new ids for the rest; the choice is deterministic and visible.
- Persisted choices are stable for a validated checkout and revision; unexamined
  and malformed inputs never produce a repair draft.

### Requirement Evidence

- Original Request Required scope 4; Acceptance criteria 3; `docs/vault-format.md`
  UUID/migration rules.
- v1-01 `NoteId` canonical UUIDv4 validation and the "never silently replace" rule.

### Error Handling and Logging

- Unreadable/malformed notes produce findings, not command failure; drafts are skipped
  with a diagnostic. `Err` is reserved for invalid arguments, unsafe paths and I/O.
- Logs contain counts and note ids only; never raw ids, paths or frontmatter text.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_identity_findings.py tests/unit/test_identity_drafts.py`
- `.venv/bin/python -m mypy src/knot_base/domain/identity_report.py src/knot_base/application/identity_plan.py`

### Acceptance Criteria

- Every note receives exactly one identity status; valid IDs are untouched; duplicates
  have a deterministic keeper and drafts for the rest; malformed frontmatter is reported
  without a draft.
- Candidate drafts carry exact edit locations and no apply capability. Task 20 verifies
  that committed drafts are XDG-only and idempotent per validated checkout and revision.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_identity_drafts.py`
- Expected: all pass; `git status --porcelain` shows no vault change after the test.

## Phase Scope and Offline Demonstration

- **In scope:** path/anchor resolution, asset ownership/hashes, identity classification
  and inert UUID drafts (dry-run by default).
- **Out of scope:** cross-note typed graph edges, automatic UUID repair, ChangeSet/apply,
  source acquisition.
- **Licensing:** no dependency; all resolution is string/index work.
- **Small offline demonstration:** resolve links in the existing vault fixture, print
  resolved/broken/ambiguous counts and generate identity drafts with a deterministic UUID
  factory into a temp XDG data root; confirm no vault byte changed.

## Phase Performance and Security Boundaries

- Link resolution is O(refs × constant candidate lookups) after O(entries) index build;
  no target is opened, fetched or traversed, and unsafe targets are rejected by string
  validation before lookup.
- Identity classification is O(notes); draft generation is O(findings); payloads are
  bounded and contain no source text or absolute paths.
- Drafts are inert (`no_apply`), XDG-only and unreachable from `ChangeApplier`.

## Phase Risks and Mitigations

- Risk: shortest-path resolution silently picks one of several same-basename notes.
  Mitigation: explicit basename index, ambiguity diagnostics and tests.
- Risk: a malicious link target escapes the vault or triggers I/O.
  Mitigation: pure string validation first, inventory-only resolution, no file opens,
  symlink entries excluded.
- Risk: migration drafts are mistaken for approved changes.
  Mitigation: `no_apply: true`, no ChangeSet/ApplyPermit import, architecture tests, XDG
  storage and explicit v1-05 ownership.
- Risk: duplicate ids corrupt structural cache keys.
  Mitigation: duplicate notes get no tree/manifest until migration; only unique valid
  ids reach Task 19.

## Phase Completion Checklist

- Link/anchor resolution, asset ownership and identity classification pass their tests.
- The fixture vault's known links/assets/ids are reported exactly (including broken and
  duplicate cases).
- Drafts are deterministic, idempotent, XDG-only and have no apply path.
- `index.md` task checkboxes are updated immediately after verified completion.
