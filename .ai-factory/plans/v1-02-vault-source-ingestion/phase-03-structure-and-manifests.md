# Phase 3: Structural tree and manifests

Plan: [index.md](index.md)
Tasks: 10–12
Depends on: Phase 2 / Tasks 6–9; v1-01 `domain/structure.py`, `domain/indexes.py`

## Objective

Turn the validated IR into v1-01 `DocumentTree` values, add a documented derived-node
matching policy for incremental invalidation, and persist versioned structural artifacts
under XDG through the single allowlisted derived writer. The vault stays untouched.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/domain/structure.py` | `StructuralNode`, `DocumentTreeEdge`, `DocumentTree`, `derive_structural_node_id`, `AssetHash` | Exact contracts to emit; node ids include parent id, ordinal, heading path and content hash. |
| `src/knot_base/domain/structure.py` | `DocumentTree.__post_init__` validation | One document root, unique sibling ordinals, edge/child agreement, acyclicity. |
| `src/knot_base/domain/indexes.py` | `IndexFingerprint`, `INDEX_SCHEMA_VERSION` | Structural artifact reuse must match note bytes, parser version and asset hashes. |
| `src/knot_base/ports.py` | `StructuralIndex.load/store/fingerprint`, `CacheStore` | Adapter must implement these protocols without canonical writes; add a derived-artifact port for application use. |
| `src/knot_base/domain/identity.py` | `NoteId`, `Revision`, `ContentHash`, `VaultFingerprint` | Artifact keys and identity boundaries. |
| `tests/unit/test_structure.py` | Ordered children/siblings, cross-note rejection, CRLF | Regression expectations for generated trees. |
| `tests/unit/test_indexes.py` | Fingerprint invalidation | Reuse rules for Task 19. |
| `tests/architecture/test_write_boundary.py` | Derived-writer allowlist from Task 5 | Only `knot_base.adapters.derived_store` may write. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/tree_builder.py` | create | IR → `DocumentTree` with heading hierarchy, block assignment, segmentation and diagnostics. |
| `src/knot_base/domain/segmentation.py` | create | Pure oversized-paragraph/list segmentation with protected-construct rules. |
| `src/knot_base/domain/manifest.py` | create | `NodeLocator`, `NoteStructureManifest`, `StructuralArtifact`, `PruneResult`, canonical payload codec, tree digest. |
| `src/knot_base/ports.py` | modify | Add `DerivedArtifactStore` (read/write JSON, list/prune keys); no writer capability. |
| `src/knot_base/domain/incremental.py` | create | Locator-based diff, invalidation sets and fallback policy. |
| `src/knot_base/adapters/derived_store.py` | create | Atomic, path-safe XDG JSON store; the only raw writer. |
| `src/knot_base/adapters/structural_store.py` | create | `StructuralIndex` implementation over `DerivedStore`. |
| `src/knot_base/bootstrap.py` | modify | Optional `structural` adapter remains `None` by default. |
| `tests/unit/test_tree_builder.py` | create | Hierarchy, spans, ordinals, segmentation, empty/limit cases. |
| `tests/unit/test_manifest_codec.py` | create | Round-trip, digest stability, corruption rejection. |
| `tests/unit/test_node_locators.py` | create | Locator matching and invalidation policy. |
| `tests/unit/test_derived_store.py` | create | Atomicity, traversal/symlink/size limits, modes. |
| `tests/integration/test_structural_snapshots.py` | create | Golden manifest snapshot for the existing vault fixture. |
| `tests/fixtures/expected/atlas.manifest.json` | create | Deterministic golden artifact; regenerated only with `UPDATE_GOLDEN=1`. |

## Task 10: Build DocumentTree from the Markdown IR

### Intent

Emit the exact v1-01 tree contract from the IR so structural manifests, retrieval and the
compiler have one hierarchy. Heading lines become section boundaries, not duplicate
block nodes; protected rich blocks are never split.

### Implementation Steps

1. Create `src/knot_base/domain/segmentation.py`:
   - `segment_blocks(blocks: tuple[MarkdownBlock, ...], raw: bytes) -> SegmentationResult`
     operating only on span metadata and bytes.
   - `paragraph` blocks larger than `MAX_BLOCK_BYTES` split at the last sentence/line
     boundary before the limit (`. `, `! `, `? `, `。`, `\n`) with a minimum segment of
      4 KiB; if no boundary exists, retain the indivisible region and diagnose it.
      Emit `oversized_paragraph_split` for actual splits. Never split a UTF-8 code
      point, an inline reference or a protected inline span.
   - `list` blocks larger than `MAX_BLOCK_BYTES` split only at top-level list-item
     boundaries (a marker at indentation 0 of the same family), never inside an item,
     nested list, fenced block or table continuation. If one item alone exceeds the
     limit, keep that item intact and emit `protected_block_too_large` for it.
   - `table`, `code`, `formula`, `image`, `diagram`, `callout`, `attachment`,
     `html_comment`, `footnote` are protected: return them intact. If one exceeds
     `MAX_BLOCK_BYTES`, emit `protected_block_too_large` and set `limit_reached=True`
     for the note; do not fabricate boundaries.
   - Every produced segment keeps the original `kind`, `heading_path` context is added by
     the tree builder, `ordinal` is recomputed by the caller, and `content_hash` is
     `ContentHash.of_bytes(raw[start:end])`. Inline refs are re-assigned to the segment
      containing their full span; a potential boundary crossing a ref is ineligible.
2. Create `src/knot_base/domain/tree_builder.py`:
    - `build_document_tree(document: MarkdownDocument, raw: bytes, note_id: NoteId) ->
      TreeBuildResult(tree: DocumentTree | None, diagnostics, limit_reached)`. Verify
      `raw` matches the IR hash and size before deriving spans. Task 11 derives locators
      from the resulting tree, so Task 10 does not depend on Task 11. The orchestration layer
     supplies a validated `NoteId`; the builder never guesses or derives one from a path.
     When the note id is missing/invalid the caller skips tree construction and records an
     identity diagnostic (Task 15), not a fake tree.
   - Empty input (`raw_size == 0`) cannot satisfy `SourceSpan`'s nonempty rule: return
     `tree=None`, diagnostic `empty_document`, no exception. A frontmatter-only file with
     bytes > 0 yields a root-only tree (frontmatter is not a tree node).
   - Root node: `node_type="document"`, `parent_id=None`, `ordinal=0`, `heading_path=()`,
     `span=LineIndex(raw).span(0, raw_size)`, `content_hash=raw_hash`,
     `node_id=derive_structural_node_id(...)`. `block_kind=None`.
   - Section construction:
     - one section node per `heading` block, ordered by source position;
     - parent = nearest preceding heading with a lower level, else root;
     - `heading_path` = ancestor heading texts (decoded, stripped of Markdown markers and
       closing hashes) plus the current heading text. Empty/whitespace heading text is
       replaced by the deterministic derived component `(untitled-<ordinal>)` so
       `StructuralNode` entries stay nonempty; the original empty text remains in the
       IR/anchor record.
      - section span = heading block start through the exclusive start of the next heading
        with level `<=` the current level anywhere in the heading stream, or EOF. Use
        block boundaries consistently so leading blank lines cannot fall outside their
        parent; a higher ancestor's next sibling closes all open child sections.
     - `content_hash = ContentHash.of_bytes(raw[span])`;
     - `ordinal` = index among the parent's ordered children (sections and blocks share
       one ordinal sequence in source order).
   - Block construction:
     - every non-heading block becomes a `block` node under the nearest preceding
       section (or root when before the first heading);
     - `block_kind = to_structural_block_kind(block.kind)`; sections never carry a block
       kind;
     - `heading_path` equals the owning section's path (or `()` under root);
     - content hash from the (possibly segmented) block;
     - `ordinal` from document order among siblings.
   - Build edges for every node except root, with the child's ordinal. Construct
     `DocumentTree(schema_version=DOCUMENT_SCHEMA_VERSION, note_id=note_id,
     raw_hash=document.raw_hash, parser_version=OBSIDIAN_PARSER_VERSION,
     newline_style=document.newline_style, root_id, nodes, edges, asset_hashes=())`.
   - `asset_hashes` stays empty in the tree; Task 12's manifest owns asset hashes so the
     tree need not be rebuilt when an attachment changes. Record this decision in the ADR.
   - If `document.limit_reached` is true, still build the best-effort tree, set
     `limit_reached=True` and let the manifest report it; the tree must remain valid.
   - Derive every id with `derive_structural_node_id(note_id=..., parent_id=..., node_type=...,
     ordinal=..., heading_path=..., content_hash=...)`; never mint a `NoteId`.
3. Add `tests/unit/test_tree_builder.py`:
   - nested headings produce the expected parent/child hierarchy and ordered siblings;
   - block before the first heading belongs to root; blocks after headings belong to the
     correct section;
   - section spans include the heading line and stop before the next peer/higher heading;
   - every node has the owning note id, a nonempty span and a content hash matching the
     raw slice;
   - frontmatter-only and zero-byte files behave as specified;
   - protected blocks over the size limit are not split and set `limit_reached`;
   - oversized paragraphs split only at allowed boundaries and never mid-codepoint;
   - oversized lists split only between top-level items; a single huge item stays intact
     with `protected_block_too_large`;
   - `children()`/`siblings()` match source order;
   - duplicate heading texts still produce distinct nodes and stable ordinals.
4. Add a property assertion in `tests/property/test_markdown_spans.py`: for arbitrary
   accepted IR, every tree node span is within raw bytes and each node's hash equals the
   slice hash.

### Required Interfaces and Contracts

- `DocumentTree` is the only structural model. No heading is turned into a canonical note.
- Heading lines belong to section spans; no separate heading block node is emitted, which
  avoids duplicated bytes and ambiguous sibling order.
- Node ids are derived, may change after edits/re-parenting/reordering, and are never
  written into Markdown or used as canonical identity.
- Section/block spans are nonempty; zero-byte notes yield no tree, not an invalid one.
- Parent section spans intentionally contain child section/block spans; this is hierarchy,
  not a coverage overlap. v1-04 deduplicates overlapping retrieval spans.

### Requirement Evidence

- HHKR scope 1–3; Original Request Required scope 2/8 and Acceptance criteria 2.
- v1-01 `structure.py` contracts and `test_structure.py` behavior.

### Error Handling and Logging

- Contract violations raise `ValueError` inside the pure builder; the adapter maps them
  to `Err("INTERNAL")` with a correlation id. Oversized/malformed content is a
  diagnostic, not an exception.
- No source text, heading text or path is logged.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_tree_builder.py tests/unit/test_structure.py tests/property/test_markdown_spans.py`
- `.venv/bin/python -m mypy src/knot_base/domain/tree_builder.py src/knot_base/domain/segmentation.py`

### Acceptance Criteria

- The existing Atlas note produces a valid tree with a document root, sections and blocks;
  parent/sibling lookup is correct and every span/hash is recoverable.
- Zero-byte and limit cases are explicit and never produce an invalid `DocumentTree`.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_tree_builder.py`
- Expected: all pass; no `NoteId` is created or modified by the builder.

## Task 11: Add node locators and incremental invalidation

### Intent

Separate "derived node id" from "how to match this node after an edit" so changed
sections invalidate narrowly, with a documented full-rebuild fallback.

### Implementation Steps

1. Create `src/knot_base/domain/manifest.py` (values only in this task; codec in Task 12):
   - `NodeLocator(node_id, parent_id, node_type, heading_path, ordinal, block_kind,
     span, content_hash, anchor, occurrence)`.
    - `occurrence` = zero-based index of this locator key among same-note nodes with the
     same `(heading_path, block_kind, anchor)`; disambiguates duplicate headings.
    - `locator_key` uses the typed tuple `(node_type, heading_path, block_kind, anchor,
      occurrence)`; do not concatenate user heading text with separators.
   - `locators_from_tree(tree, document) -> tuple[NodeLocator, ...]` sorted by span start
     then ordinal; section anchors come from the heading record; block anchors from
     `BlockAnchor`.
2. Create `src/knot_base/domain/incremental.py`:
   - `NodeChangeKind = Literal["unchanged", "added", "removed", "modified", "moved"]`.
   - `NodeChange(kind, old: NodeLocator | None, new: NodeLocator | None)`.
   - `IncrementalPlan(previous_digest, next_digest, changes, invalidated_node_ids,
     reusable_node_ids, reuse_ratio, fallback_full_rebuild, reason_code)`.
   - `diff_locators(previous, next) -> IncrementalPlan` with this fixed order:
     1. exact `node_id` match → `unchanged` if content hash equal, else `modified`;
     2. same `locator_key` + equal content hash → `moved`/`unchanged` by span;
     3. same `locator_key`, different content hash → `modified`;
     4. unique content-hash match elsewhere → `moved`;
     5. remaining old → `removed`; remaining new → `added`.
    - Locator/content matches describe semantic correspondence. An unchanged block
      whose parent ID changed needs a new node key, and a shifted span invalidates
      stale location metadata even when the ID survives. Only exact ID and data matches
      enter `reusable_node_ids`; invalidate old ID keys plus modified/moved ranges.
    - Match ratio = unambiguous matched old locators / max(1, previous node count).
      If `< 0.70` or the ordered heading skeleton changed, set
      `fallback_full_rebuild=True` with a reason and invalidate every old key.
   - `plan_to_payload(plan)` deterministic; no timestamps.
3. Add `tests/unit/test_node_locators.py`:
   - unchanged tree → all `unchanged`, ratio `1.0`, no fallback;
   - edit one paragraph → that block and its ancestor sections/root `modified`; a sibling
     section and its blocks `unchanged`;
   - move a block to another section → `moved` plus ancestor invalidation;
   - add/remove a section → `added`/`removed`, parent modified;
   - heading rename with same body → section locator changes, fallback reason
     `heading_skeleton_changed` when enough nodes move;
   - path-only rename with identical bytes and note id → same tree digest, same node ids,
     all `unchanged`;
    - rewrite with fewer than 70% unambiguous matches → full rebuild; same-length
      paragraph edit → sibling locator still matches but its old ID cannot be reused;
   - duplicate headings use distinct `occurrence` values and do not collide;
   - plan payload is stable across runs.
4. Document the policy in `docs/markdown-ir.md` (Task 23 finalizes): ids are
   stable-*as-possible*, not a contract; edits/re-parenting/ordinal changes may change
   them; integrity comes from `NoteId` plus content hashes and explicit invalidation.

### Required Interfaces and Contracts

- `NodeId` is never used as canonical identity; `NoteId` remains unchanged across rename.
- `fallback_full_rebuild` is the honest answer when matching is unreliable; do not claim
  narrow invalidation in that case.
- `occurrence` and `anchor` make duplicate headings deterministic.

### Requirement Evidence

- HHKR scope 4; Original Request Acceptance criteria 1 and Additional acceptance checks
  (path rename, changed sections, documented fallback).

### Error Handling and Logging

- Pure functions raise `ValueError` for mismatched note ids between artifacts; adapters
  return `Err`. No source bytes or path lists are logged.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_node_locators.py`
- `.venv/bin/python -m mypy src/knot_base/domain/incremental.py src/knot_base/domain/manifest.py`

### Acceptance Criteria

- Small edits preserve logical correspondence where possible; all changed IDs and
  spans invalidate cached consumers. Path-only renames preserve UUIDs and tree IDs;
  unreliable matches trigger full rebuild with a reason.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_node_locators.py`
- Expected: all pass, including the path-rename identity case.

## Task 12: Persist versioned structural manifests and snapshots

### Intent

Store deterministic artifacts under XDG, implement `StructuralIndex`, and prove golden
stability and corruption handling without touching the vault.

### Implementation Steps

1. Complete `src/knot_base/domain/manifest.py`:
   - `STRUCTURE_MANIFEST_SCHEMA_VERSION = 1`.
   - `NoteStructureManifest(schema_version, path, note_id, raw_hash, raw_size,
     newline_style, parser_version, document_schema_version, tree_digest,
      node_locators, asset_hashes, diagnostics, coverage, limit_reached)`; validation:
     relative path, UUID note id, sorted unique asset hashes, nonempty parser version,
     `document_schema_version == DOCUMENT_SCHEMA_VERSION`, `tree_digest` 64 hex.
    - `StructuralArtifact(manifest, tree)`; `build_artifact(path, document, tree,
      locators, diagnostics, asset_hashes)` computes `tree_digest` over the tree payload.
    - Add a strict codec for path-independent parse metadata (`MarkdownDocument` and
      pathless diagnostics); key it by raw hash, IR schema and parser version. Reattach
      current paths only on projection. Verify stored size/hash/versions and declared
      coverage when loading. Cached parse metadata must retain the frontmatter, anchors
      and refs needed by Tasks 13–15 without another parse.
   - `tree_to_payload(tree)`, `tree_from_payload(payload)`, `artifact_to_payload`,
     `artifact_from_payload` with explicit schema checks. Spans serialize as six ints;
     nodes/edges in stable order; no floats, timestamps or host paths. Decoding rejects
     unknown schema, duplicate ids, malformed spans/hashes and tree/manifest disagreement
     (`tree_digest_mismatch`).
   - `artifact_digest(artifact)` = SHA-256 over canonical JSON bytes (adapter supplies
     sorted-key UTF-8 encoding).
   - `PruneResult(deleted, kept, bytes_freed)` for the derived-store prune port; counts
     are nonnegative and deterministic.
2. Add `DerivedArtifactStore(Protocol)` to `ports.py`:
   ```python
   class DerivedArtifactStore(Protocol):
       def read_json(self, key: CacheKey, limit: int) -> Result[dict[str, object] | None]: ...
        def write_json(self, key: CacheKey, payload: dict[str, object], *, max_bytes: int) -> Result[None]: ...
   ```
   `DerivedStore` implements this port; application code depends only on the port.
3. Create `src/knot_base/adapters/derived_store.py`:
    - `DerivedStore` receives a pinned XDG directory capability from `bootstrap.py`,
      never a vault `Path`. Bootstrap checks overlap in either direction and validates
      the selected root before any creation. Open ancestors and descendants without
      following symlinks and anchor all create/read/replace/delete operations to
      verified descriptors; require owned/private store directories.
   - Key validation: `CacheKey` must match `^[a-z0-9][a-z0-9/_-]{0,255}$`, at most 8
     segments, no `.`/`..`, no leading `/`; map key segments to a path under root.
   - `read_json(key, limit) -> Result[dict | None]` → `NOT_FOUND`→`None`,
     `UNSAFE_PATH` for symlink/absolute, `IO_FAILURE` for invalid JSON (caller may delete).
   - `write_json(key, payload, *, max_bytes=MAX_MANIFEST_JSON_BYTES) -> Result[None]`:
     encode sorted keys, reject payloads over the caller limit (inventory uses
      `MAX_INVENTORY_JSON_BYTES`), create a unique per-attempt temporary with `os.open(O_CREAT|O_EXCL|
     O_WRONLY|O_NOFOLLOW|O_CLOEXEC, 0o600)`, `os.write`, `os.fsync`, `os.replace`, fsync
     parent; clean temp on failure; re-writing identical bytes is idempotent.
    - Defer deletion of published artifacts to Task 21; temporary cleanup is scoped to
      the current attempt. Make `list_keys`/`prune` part of the port when Task 21 implements
      them, rather than require incomplete methods here.
   - No `Path.write_text`, no vault handle, no approval import.
4. Create `src/knot_base/adapters/structural_store.py`:
   - `FileStructuralIndex(store: DerivedStore, vault: VaultFingerprint, parser_version:
     str)` implements `StructuralIndex`.
   - Keys (all under the derived store root):
      `structural/<vault fingerprint>/<note_id>/<fingerprint digest>/tree`.
      Derive the local `Revision` from canonical `IndexFingerprint` fields, including
      the asset hashes and versions. `load` and `fingerprint` take the same revision.
   - `store(tree, fingerprint)`: require `fingerprint.note_id == tree.note_id`,
     `fingerprint.note_content_hash == tree.raw_hash`, `fingerprint.parser_version ==
      tree.parser_version`; persist the tree and fingerprint together in one atomic
      envelope. Task 19 publishes manifests through its generation pointer and validates
      the tree revision/digest before referencing it.
    - `load`: decode the tree; missing → `Err("NOT_FOUND")` (caller rebuilds); corruption →
     `Err("IO_FAILURE")` with a `cache_corrupt` diagnostic at the orchestration layer.
   - `fingerprint`: reconstruct `IndexFingerprint` from the stored metadata with
     `index_kind="structural"`, `index_version="structural-v1"`, parser version and asset
     hashes; missing/corrupt → `Err` as above.
5. Create `tests/unit/test_manifest_codec.py`:
   - tree/artifact round-trip for a fixture tree; byte-identical payload across two
     encodes; digest changes when raw hash, node content or asset hash changes;
   - malformed schema, duplicate node id, invalid span, unsorted assets and digest
     mismatch are rejected;
   - payload has no absolute path, timestamp or float.
6. Create `tests/unit/test_derived_store.py`:
   - traversal (`../x`), absolute, empty, dot, overlong and 9-segment keys rejected;
    - symlinked ancestors/root/key rejected; both directions of XDG/vault overlap
      rejected by composition before any directory creation;
   - file mode `0600`, directory `0700`; overwrite identical is idempotent;
   - simulate failure before `replace` and assert no temp file remains;
   - payload over limit rejected; corrupt JSON read returns `IO_FAILURE`;
   - concurrent writes from two processes/threads leave a valid final file.
7. Create `tests/integration/test_structural_snapshots.py`:
   - parse `tests/fixtures/vault/Atlas.md`, build tree/artifact and compare
     `artifact_to_payload` against `tests/fixtures/expected/atlas.manifest.json`;
   - `UPDATE_GOLDEN=1` rewrites the fixture, default mode only compares;
   - assert the vault fixture hashes are unchanged before/after;
   - `git diff --check` clean.
8. Update `tests/architecture/test_derived_write_boundary.py` with API assertions for
   `DerivedStore`: no vault path, no approval/ChangeApplier types, only `CacheKey`.

### Required Interfaces and Contracts

- Structural artifacts are derived and rebuildable. They live under
  `XDG_CACHE_HOME/knot-base/structural/...`, never in the vault or Git.
- `IndexFingerprint` reuse requires equal note bytes, parser version and asset hashes;
  Task 19 refuses to reuse a stale fingerprint.
- Manifest JSON is deterministic: sorted keys, LF, UTF-8, no timestamps, no absolute
  paths. `UPDATE_GOLDEN=1` is the only way to rewrite snapshots.
- A corrupt artifact is never treated as valid; callers may delete and rebuild.

### Requirement Evidence

- HHKR scope 5; Original Request Required scope 7/8; v1-01 `IndexFingerprint`.
- `docs/vault-format.md` local-vs-canonical ownership.

### Error Handling and Logging

- `Result` codes: `UNSAFE_PATH`, `NOT_FOUND`, `IO_FAILURE`, `INVALID_ARGUMENT`.
- Corruption is diagnosed with `cache_corrupt` (orchestration) and recovered by rebuild;
   no source text or key contents are logged.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_manifest_codec.py tests/unit/test_derived_store.py tests/integration/test_structural_snapshots.py tests/architecture/test_derived_write_boundary.py`
- `.venv/bin/python -m mypy src/knot_base/domain/manifest.py src/knot_base/adapters/derived_store.py src/knot_base/adapters/structural_store.py`

### Acceptance Criteria

- The Atlas artifact is byte-identical across runs, round-trips through the codec and is
  stored/reloaded under XDG without changing the vault.
- Invalid keys/paths and corrupted artifacts fail closed and are recoverable by deletion.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_derived_store.py tests/integration/test_structural_snapshots.py`
- Expected: snapshot matches; run twice and confirm identical bytes.

## Phase Scope and Offline Demonstration

- **In scope:** tree construction, segmentation, locators/diff policy, manifest codec,
  derived store, structural index and golden snapshot.
- **Out of scope:** link/asset reports, identity drafts, source import, retrieval,
  lexical/semantic/graph indexes.
- **Licensing:** no dependency; JSON/hash/fs work uses the standard library only.
- **Small offline demonstration:** parse and tree-build `Atlas.md`, write the artifact to
  a temp XDG cache, read it back and compare the manifest bytes across two runs; verify
  the vault hash is unchanged.

## Phase Performance and Security Boundaries

- Tree construction is O(nodes + edges) with bounded heading depth and sibling ordinals;
  segmentation is linear in block bytes and never splits protected constructs.
- Manifest codec is O(nodes + assets); JSON size is capped by
  `MAX_MANIFEST_JSON_BYTES`/`MAX_INVENTORY_JSON_BYTES`; writes are atomic, `0600`, and
  confined to XDG cache/data.
- No canonical writer, approval capability or vault path is reachable from the artifact
  store; corruption is rejected rather than repaired by guessing.

## Phase Risks and Mitigations

- Risk: derived node ids are mistaken for stable identity.
  Mitigation: Task 11 documents and tests the matcher/fallback; `NoteId` remains the only
  canonical identity.
- Risk: section/block spans overlap or leave gaps.
  Mitigation: coverage already partitions blocks; tree builder assigns each block once and
  tests hash every slice.
- Risk: cache writes escape XDG or become canonical writes.
  Mitigation: one allowlisted writer, key/path validation, vault-root rejection and
  architecture tests.
- Risk: golden files drift silently.
  Mitigation: compare by default; explicit `UPDATE_GOLDEN=1`; vault hash guard.

## Phase Completion Checklist

- `DocumentTree` is built from the IR with correct spans, ordinals and hashes.
- Locator matching and fallback are documented by tests, including rename behavior.
- Structural artifacts round-trip deterministically and live only under XDG.
- `StructuralIndex` and the derived store pass architecture and corruption tests.
- `index.md` task checkboxes are updated immediately after verified completion.
