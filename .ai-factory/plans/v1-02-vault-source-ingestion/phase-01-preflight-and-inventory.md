# Phase 1: Preflight and inventory foundation

Plan: [index.md](index.md)
Tasks: 1–5
Depends on: none (consumes the verified v1-01 foundation)

## Objective

Prove the v1-01 foundation is actually usable, then deliver a deterministic, read-only
vault inventory with guarded filesystem access and a narrow, test-enforced exception for
derived XDG writes. No note is parsed yet; this phase produces the inventory and safety
substrate every later phase consumes.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/domain/identity.py` | `NoteId`, `ContentHash`, `VaultRelativePath`, `VaultFingerprint` | Typed identity/paths for inventory entries and digests; `VaultRelativePath` already rejects `..`, absolute paths, NUL, backslash and non-UTF-8. |
| `src/knot_base/domain/results.py` | `Result`, `Ok`, `Err`, `Issue`, `err`, `Error` | Every new edge returns `Result`; no exceptions cross the CLI. |
| `src/knot_base/domain/structure.py` | `SourceSpan`, `AssetHash`, `DocumentTree`, `DOCUMENT_SCHEMA_VERSION = 1` | Phase 3 must emit these unchanged; diagnostics also need exact spans. |
| `src/knot_base/runtime/safe_read.py` | `open_root`, `read_regular`, `_read_all` | Existing pinned-descriptor read. Needs a streaming hash helper without weakening swap checks. |
| `src/knot_base/runtime/paths.py` | `discover`, `identify_vault`, `VaultIdentity` | Vault root selection, symlink rejection and device/inode binding already exist. |
| `src/knot_base/runtime/settings.py` | `MAX_CONFIG_BYTES`, `ALLOWED_TOP_LEVEL`, `_parse`, `Settings` | Vault exclusions must be added without accepting unknown keys. |
| `src/knot_base/ports.py` | `VaultRepository`, `CacheStore` | New inventory port must not become a canonical writer. |
| `src/knot_base/bootstrap.py` | `ReadAnalysisBundle`, `compose_read_analysis` | Sole composition root must wire the new inventory adapter as optional. |
| `src/knot_base/cli.py` | `build_parser`, `_run_doctor`, `_doctor_payload`, `EXIT_CODES` | Pattern for the new `kb vault inspect` command and JSON projection. |
| `src/knot_base/diagnostics.py` | `SAFE_OPERATIONS`, `DiagnosticSink.emit` | New operations must be allowlisted; source text must never enter logs. |
| `tests/architecture/test_write_boundary.py` | `check_source`, `ALLOWED_WRITER_HOLDERS`, `WRITE_METHODS`, `WRITE_FLAGS` | Currently blocks every raw write in the package; derived caches need one narrow, tested exception. |
| `tests/conftest.py` | `fixture_vault`, `deterministic_env`, `file_hashes` | Reuse for read-only and repeatability assertions. |
| `tests/fixtures/vault-manifest.json` | `files.<path>.sha256`, `broken_links` | Existing manifest convention for byte-level fixture evidence. |
| `tests/unit/test_safe_read.py` | traversal/symlink/hardlink/swap cases | Regression suite that must keep passing after the hash refactor. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `docs/v1-01-existing-plan-and-implementation-retrofit.md` | create | Per-contract reconciliation record required by the plan preflight. |
| `src/knot_base/domain/diagnostics.py` | create | Shared `Diagnostic`, `DiagnosticCode` and bounded diagnostic collection used by inventory, parser, links and manifests. |
| `src/knot_base/domain/vault.py` | create | Inventory entry/kind/media-type values, stats, digest and serialized payload shape. |
| `src/knot_base/domain/limits.py` | create | Central bounded constants used by inventory, parser, links, manifests and sources. |
| `src/knot_base/ports.py` | modify | Add `VaultInventoryProvider` and request/result wiring; no writer capability. |
| `src/knot_base/runtime/safe_walk.py` | create | Descriptor-relative, no-follow recursive inventory walker. |
| `src/knot_base/runtime/safe_read.py` | modify | Add streaming `hash_regular`/`open_regular` while preserving `read_regular` semantics. |
| `src/knot_base/runtime/settings.py` | modify | Add validated `vault.exclude` and `vault.include_obsidian`. |
| `src/knot_base/adapters/__init__.py` | create | New inward-importing adapter package. |
| `src/knot_base/adapters/vault_scan.py` | create | Compose `safe_walk` + hashing into `VaultInventoryProvider`. |
| `src/knot_base/application/inventory.py` | create | Validate inventory invariants, compute digest and summary. |
| `src/knot_base/bootstrap.py` | modify | Optional `inventory` component in the read/analysis bundle. |
| `src/knot_base/cli.py` | modify | Add `kb vault inspect`; no new command output outside this module. |
| `src/knot_base/diagnostics.py` | modify | Add `vault_inspect` (and later v1-02 operations) to `SAFE_OPERATIONS`. |
| `tests/architecture/test_write_boundary.py` | modify | Allow only `knot_base.adapters.derived_store`; tighten adapter imports. |
| `tests/architecture/test_derived_write_boundary.py` | create | Negative tests for the derived-writer exception. |
| `tests/unit/test_inventory_contracts.py` | create | Domain validation, ordering, digest and stat tests. |
| `tests/unit/test_safe_walk.py` | create | Symlink/special/hardlink/case/UTF-8/exclusion tests. |
| `tests/unit/test_safe_read.py` | modify | Add streaming hash, limit and concurrent-change cases. |
| `tests/unit/test_runtime.py` | modify | Config tests for `vault.exclude`/`include_obsidian` and unknown keys. |
| `tests/integration/test_vault_inspect_cli.py` | create | CLI text/JSON, exit codes and read-only assertions. |

## Task 1: Reconcile the v1-01 retrofit and record the preflight gate

### Intent

The requested `v1-01-existing-plan-and-implementation-retrofit.md` is absent. The plan
must not pretend the foundation is reconciled. This task writes the missing record from
real evidence and makes every later task conditional on its result.

### Implementation Steps

1. Create `docs/v1-01-existing-plan-and-implementation-retrofit.md` (documentation, not
   under `paths.plans`, so plan discovery cannot mistake it for an active plan) with
   these sections:
   - `## Scope` — v1-01 Tasks 1–18 and the HHKR retrofit boundaries. Cite the
     predecessor's retrofit amendment, numbered graph and current roadmap separately;
     distinguish shipped contracts from downstream ownership and locally unrun release gates.
   - `## Verified Contracts` — one row per contract: `NoteId`/`StructuralNodeId`,
     `SourceSpan`, `DocumentTree`, `IndexFingerprint`, retrieval/context contracts,
     provider metadata, read/review/apply bundles, guarded reads, error taxonomy.
   - `## Gate Results` — exact commands and observed output.
   - `## Gaps` — qualified wheelhouse, network-isolated CI, SQLite/FTS5 blocker,
     first-party `CC0-1.0` release question, missing `AGENTS.md`.
   - `## v1-02 Readiness` — `CONDITIONAL PASS` while the Task 1 gate passes locally;
     `BLOCKED` if any named contract below is missing or contradicts the code.
2. Verify each named contract by reading the source, not the old plan:
   - `src/knot_base/domain/identity.py`: `NoteId` is canonical lowercase UUIDv4;
     `StructuralNodeId` is a `NewType`; `VaultRelativePath` rejects `..`/absolute/NUL.
   - `src/knot_base/domain/structure.py`: `SourceSpan` is half-open with UTF-8 bytes;
     `DocumentTree` validates one root, ordered edges and acyclicity;
     `derive_structural_node_id` includes note id, parent id, type, ordinal, heading path
     and content hash; `MAX_HEADING_DEPTH == 64`.
   - `src/knot_base/domain/indexes.py`: `IndexFingerprint` is equality-based and
     `INDEX_SCHEMA_VERSION == 1`.
   - `src/knot_base/ports.py`: `DocumentParser`, `VaultRepository`, `SourceStore`,
     `StructuralIndex`; no writer capability in read/analysis protocols.
   - `tests/architecture/test_write_boundary.py` and `test_retrieval_boundaries.py`
     still pass.
3. Run and record, from the repository root:
   - `.venv/bin/python --version`
   - `TMPDIR=/tmp/opencode .venv/bin/python -m pytest -q --basetemp=/tmp/opencode/kb-preflight`
   - `.venv/bin/python -m ruff check src tests tools`
   - `.venv/bin/python -m ruff format --check src tests tools`
   - `.venv/bin/python -m mypy`
   - `.venv/bin/kb version`
   - `.venv/bin/kb doctor --json`
   - `git symbolic-ref --short HEAD` and `git status --porcelain=v1`
4. Record the shared-`/tmp/opencode` teardown warning observed during planning: pytest
   can fail in `pytest_unconfigure` when an unrelated `garbage-*` directory exists. The
   documented command therefore uses a dedicated `--basetemp`. Do not "fix" this by
   changing repository code.
5. Record the qualified artifact and installed/network gate results with the exact commands:
   `tools/check_dependencies.py --phase artifacts --platform linux-x86_64-cpython312 --wheelhouse "$KB_WHEELHOUSE"`
   and `unshare --user --map-root-user --net -- bash ci/check-linux.sh
   linux-x86_64-cpython312 "$KB_WHEELHOUSE"`. Record `NOT RUN` only when the prerequisite
   is absent; otherwise record the observed results.
6. Stop if any contract mismatches. Otherwise mark `CONDITIONAL PASS` and continue.

### Required Interfaces and Contracts

- The document is evidence, not a plan: it must cite paths/symbols and exact command
  output. No invented PASS values.
- Task 1 does not change product code, dependencies, Git state or `.ai-factory/config.yaml`.
- The retrofit record may be updated later only with new command evidence.

### Requirement Evidence

- Preflight paragraph in the Original Request (retrofit requirement).
- v1-01 `index.md` "Retrofit Amendment (2026-12-07)" and Phase 5 evidence table.

### Error Handling and Logging

- If a contract is missing, write `BLOCKED` with the exact missing symbol and stop the
  plan. Do not create a competing contract.
- No source bytes, absolute user paths or Git diffs are copied into the record.

### Tests

No product tests are added. The task's evidence is the re-run suite and static checks.

### Acceptance Criteria

- The retrofit file exists, names every consumed v1-01 contract and records real output.
- `CONDITIONAL PASS` is supported by a passing local suite and static checks.
- Any locally unrun qualification is visible as `NOT RUN` with its missing prerequisites.

### Verification

- `test -f docs/v1-01-existing-plan-and-implementation-retrofit.md`
- `grep -n "CONDITIONAL PASS\|BLOCKED\|NOT RUN" docs/v1-01-existing-plan-and-implementation-retrofit.md`
- Expected: the file exists and the status reflects the observed commands.

## Task 2: Define vault inventory and diagnostic contracts

### Intent

Fix the inventory vocabulary before any filesystem code exists so adapters, CLI, links,
identity and incremental scans share one deterministic model.

### Implementation Steps

1. Create `src/knot_base/domain/limits.py` with frozen module constants and no I/O:
   - `MAX_WALK_DEPTH = 128`
   - `MAX_INVENTORY_ENTRIES = 250_000`
   - `MAX_NOTE_BYTES = 8 * 1024 * 1024`
   - `MAX_HASH_BYTES = 64 * 1024 * 1024`
   - `MAX_FRONTMATTER_BYTES = 64 * 1024`
   - `MAX_BLOCKS_PER_NOTE = 50_000`
   - `MAX_BLOCK_BYTES = 64 * 1024`
   - `MAX_INLINE_REFS_PER_BLOCK = 10_000`
   - `MAX_LINK_TARGET_CHARS = 1024`
   - `MAX_DIAGNOSTICS_PER_RUN = 10_000`
   - `MAX_MANIFEST_JSON_BYTES = 32 * 1024 * 1024`
   - `MAX_INVENTORY_JSON_BYTES = 96 * 1024 * 1024`
   - `MAX_SOURCE_BYTES = 32 * 1024 * 1024`
   - `MAX_CONFIG_EXCLUDES = 256`
2. Create `src/knot_base/domain/diagnostics.py`:
   - `DiagnosticCode = Literal[...]` covering at least:
     `symlink_skipped`, `special_file_skipped`, `multiply_linked_file`, `cross_device_file`,
     `invalid_utf8_name`, `case_collision`, `ignored_directory`, `note_too_large`,
     `asset_too_large_to_hash`, `hash_failed`, `unreadable_file`, `dirty_worktree`,
     `git_unavailable`, `entry_limit_reached`, `duplicate_path`, `unsorted_entries`, `non_lowercase_extension`,
     `frontmatter_missing`, `frontmatter_unparseable`, `frontmatter_duplicate_key`,
     `frontmatter_unsupported_construct`, `duplicate_heading`, `empty_heading_text`,
     `duplicate_block_id`,
     `unresolved_heading_anchor`, `unresolved_block_anchor`,
     `ambiguous_link`, `missing_link_target`, `case_mismatch_link`, `unsafe_link_target`,
     `missing_attachment`, `orphan_attachment`, `duplicate_basename`,
     `source_link_unresolved_until_v1_03`, `unclosed_wikilink`, `empty_link_target`,
     `nested_link_ignored`, `link_target_too_long`, `malformed_embed`, `split_inline_ref`,
     `transclusion_not_expanded`, `active_content_dropped`,
     `unsupported_media_type`, `import_coverage_gap`, `parse_limit_reached`,
     `unclosed_fence`, `unclosed_math`, `unclosed_html_comment`, `invalid_utf8_content`,
     `empty_document`, `protected_block_too_large`, `oversized_paragraph_split`,
     `tree_digest_mismatch`,
     `duplicate_note_id`, `missing_note_id`, `non_uuid_note_id`, `malformed_note_id`,
     `stale_inventory`, `checkpoint_discarded`, `cache_corrupt`, `cache_size_exceeded`.
   - `Diagnostic(code, severity, path, span, subject_ref)` where `path` and `span` are
     optional, `subject_ref` is a bounded stable identifier (target path, note id or link
     target) and is **not** free source text. `severity` reuses `Severity`.
   - `DiagnosticBag`: append with `MAX_DIAGNOSTICS_PER_RUN` cap, deterministic sort by
     `(path or "", span.start_byte if span else -1, code, subject_ref or "")`, and a
     `truncated: bool` flag. Expose `to_payload()` with primitives only.
3. Create `src/knot_base/domain/vault.py`:
   - `INVENTORY_SCHEMA_VERSION = 1`.
   - `InventoryEntryKind = Literal["note", "attachment", "metadata", "original", "ignored", "symlink", "special"]`.
   - `InventoryEntry(path, kind, size, content_hash, media_type, note_id, link_count)`:
     `content_hash: ContentHash | None` (None when over `MAX_HASH_BYTES` or unreadable),
     `media_type: str` from a fixed map, `link_count` from `stat` (for diagnostics only,
     never serialized as a device path).
   - `VaultInventory(schema_version, entries, diagnostics, git_head, git_dirty, complete)` with
     `__post_init__` enforcing: schema `1`; entries strictly sorted by `path.value`;
     unique paths; `size >= 0`; `link_count >= 1`; diagnostics at most
     `MAX_DIAGNOSTICS_PER_RUN` and sorted by `(path, span start, code, subject_ref)`;
     `git_head` is `None` or a 40/64 lowercase hex object id.
   - `InventoryStats` computed property: counts per kind plus `diagnostics_by_severity`.
   - `media_type_for(path: VaultRelativePath) -> str` and `is_markdown(path)` using a
     fixed extension map (`.md` → `text/markdown`, images, `.pdf`, audio/video,
     `.canvas` → `application/json`, unknown → `application/octet-stream`). Only a
     lowercase `.md` suffix is a note, matching Obsidian on case-sensitive Linux; a
     differently-cased suffix (`.MD`) is an attachment with a `non_lowercase_extension`
     info diagnostic and its original path preserved.
   - `inventory_digest(inventory) -> ContentHash`: SHA-256 over a canonical byte payload
     containing `INVENTORY_SCHEMA_VERSION` plus `(path, kind, size, content_hash,
     media_type)` for every entry in order; a missing hash encodes as the empty string.
     Exclude `note_id` (identity migration is not a content change), diagnostics, Git head
     and all host paths so content changes alone change the digest.
   - `inventory_to_payload(inventory) -> dict[str, object]` with only JSON primitives and
     relative paths. Task 19 adds the matching strict `inventory_from_payload` decoder
     (pure, no I/O) when inventory snapshots are persisted.
4. Add `VaultInventoryProvider(Protocol)` to `src/knot_base/ports.py`:
   ```python
   class VaultInventoryProvider(Protocol):
       def scan(self, root: Path, rules: InventoryRules) -> Result[VaultInventory]: ...
   ```
   `InventoryRules` lives in `domain/vault.py` and carries `excluded_dirs:
   tuple[VaultRelativePath, ...]`, `include_obsidian: bool`, `max_entries: int`,
   `max_hash_bytes: int`, `max_depth: int` with validation and defaults from `limits.py`.
   Import it in `ports.py`; do not add any writer reference.
5. Add `tests/unit/test_inventory_contracts.py`:
   - unsorted/duplicate entries rejected; negative size/link count rejected;
   - digest is stable across repeated construction and changes when path, bytes, kind or
     media type changes; changing only `note_id` does not change the inventory digest;
   - digest ignores diagnostics/Git head;
   - markdown/media detection; `.MD` flagged by the caller, not silently normalized;
   - payload contains no absolute paths and sorts keys;
   - limits reject oversized diagnostics/entries.

### Required Interfaces and Contracts

- Inventory is derived, read-only data. It never carries a vault root path or device
  path, never contains source text, and is safe to serialize under XDG.
- `InventoryEntry.path` is a `VaultRelativePath`; `NoteId` is the canonical UUIDv4 and
  may be `None` until Task 15 classifies identity.
- `inventory_digest` is the revision token used by structural manifests and checkpoints.

### Requirement Evidence

- Original Request Required scope 1 (inventory fields, exclusions, duplicate filenames,
  case-sensitive paths, UTF-8) and 7 (change detection).
- v1-01 `identity.py` (`VaultRelativePath`, `ContentHash`) and `results.py` (`Issue`).

### Error Handling and Logging

- Domain construction raises `ValueError` for contract violations; adapters convert
  filesystem failures to `Err` codes. Domain modules never log.
- Diagnostics are data; the CLI may render them, but forbidden fields must not enter
  `DiagnosticSink`.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_inventory_contracts.py`
- `.venv/bin/python -m mypy src/knot_base/domain/vault.py src/knot_base/domain/limits.py`

### Acceptance Criteria

- A canonical inventory payload is byte-identical across repeated runs and independent
  of host paths; invalid order/duplicates/limits fail closed.
- `VaultInventoryProvider` is importable from `ports` with no writer capability.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_inventory_contracts.py`
- Expected: all tests pass; the module imports only `hashlib`, `dataclasses`, `typing`
  and `knot_base.domain`.

## Task 3: Implement the guarded read-only vault walker

### Intent

Enumerate an untrusted vault tree without following symlinks, escaping the root, reading
special files or changing a byte. The walker is the only place that enumerates paths.

### Implementation Steps

1. Refactor `src/knot_base/runtime/safe_read.py` internally without changing
   `read_regular` behavior:
   - Extract the pinned-open/verify sequence into private helpers
     `_pin_regular(root_fd, path, file_check) -> Result[tuple[int, os.stat_result]]` and
     `_reopen_verified(pinned, metadata) -> Result[int]`.
   - Add `@contextmanager open_regular(root_fd, path, *, file_check=None)` yielding a
     verified readable descriptor and closing it on exit.
   - Add `hash_regular(root_fd, path, *, limit, file_check=None) -> Result[ContentHash]`
     that streams in 64 KiB chunks, stops at `limit + 1`, re-checks `st_size`/`st_mtime_ns`
     after the final chunk and returns `INVALID_ARGUMENT` if the file exceeds `limit`,
      `IO_FAILURE` if it changed during hashing, `UNSAFE_PATH` for non-regular/symlink/
      multiply-linked/cross-device targets, `NOT_FOUND` when absent.
    - Keep `/proc/self/fd` reopening and fail closed when procfs is unavailable.
    - Bind root and child opens to validated descriptor metadata. Walk absolute root
      components with no-follow directory opens, compare the opened root with
      `VaultIdentity.device/inode`, and compare each descended directory's `fstat` with
      its observed device/inode/type. Check intermediate devices below the vault root
      and verify the hashed file still matches its inventory observation.
2. Create `src/knot_base/runtime/safe_walk.py`:
   - Constants: `DEFAULT_EXCLUDED_DIRS = frozenset({".git", ".obsidian", ".trash",
     "node_modules", ".venv", "__pycache__", ".pytest_cache", ".mypy_cache",
     ".ruff_cache", ".hypothesis", "build", "dist", ".idea", ".vscode"})` and
     `DEFAULT_EXCLUDED_FILES = frozenset({".DS_Store"})`.
   - `WalkedNode(path, entry_type, size, link_count, device, inode)` where `entry_type`
     is `dir|file|symlink|special`; no hashes yet.
   - `walk_nodes(root_fd: int, rules: InventoryRules) -> Result[WalkResult]` with
     `WalkResult(nodes, diagnostics, truncated: bool)`.
   - Iterative depth-first traversal with an explicit stack; duplicate the root
     descriptor per directory frame; use `os.scandir(fd)` and `os.open(name,
     O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC, dir_fd=fd)` for children. Never call
     `os.walk`, `Path.rglob`, `resolve()` or `stat()` by path.
    - Apply built-in directory names by exact segment and configured exclusions by exact
      vault-relative directory prefix. `include_obsidian=True` removes
     `.obsidian` from the excluded set but `.obsidian` files are classified `metadata`.
    - For each entry, `lstat` via `dir_fd`; if symlink → diagnostic `symlink_skipped` and
     no descent; if not regular file or directory → `special_file_skipped`; if
      a regular file has `st_nlink != 1` → `multiply_linked_file`; if `st_dev != root_device` →
     `cross_device_file`; all skipped entries are still reported as inventory entries
     with `kind="symlink"|"special"` and `content_hash=None`.
   - Reject names that are not strict UTF-8 or exceed 255 bytes (`invalid_utf8_name`,
     skip); enforce `MAX_WALK_DEPTH` (`parse_limit_reached`/`entry_limit_reached`) and
     `max_entries` with a single final `entry_limit_reached` diagnostic.
   - Detect case collisions by accumulating `casefold(path)` → first path; second path
     gets `case_collision` with `subject_ref=str(first_path)`. Do not merge entries.
    - Traverse in deterministic lexical order even when a limit is reached. Set
      `complete=False` for truncated or unreadable subtrees; intentional exclusions
      do not make the inventory incomplete. Prune `.git` before constructing
      `VaultRelativePath`, which rejects that segment; use a pathless diagnostic if needed.
3. Create `src/knot_base/adapters/vault_scan.py` implementing `VaultInventoryProvider` as
   `FileSystemVaultInventoryProvider`:
   - `scan(root, rules)` calls `identify_vault(root)` (Task 1 contract), opens the root
     with `open_root`, calls `walk_nodes`, then classifies each node via
     `media_type_for`/path rules: `.md` → `note`, `.knowledge/...` → `metadata` or
     `original`, other regular files → `attachment`, excluded/skipped → `ignored` or
     the skip kind. Hash regular files up to `rules.max_hash_bytes` with
     `hash_regular`; on failure emit `hash_failed`/`unreadable_file` and leave hash
     `None`. Notes larger than `MAX_NOTE_BYTES` still get a hash when within
     `max_hash_bytes` but get `note_too_large` and are not parsed later.
   - `note_id` stays `None` in this task; Task 15 fills it from frontmatter.
    - Return `Ok(VaultInventory)` with `git_head=None`, `git_dirty=None` until Task 20;
      carry the walk's completeness state through the payload.
   - Do not import `knot_base.application` or `knot_base.ports.ChangeApplier`; only
     domain/runtime/adapters.
4. Create `src/knot_base/application/inventory.py`:
   - `scan_inventory(provider, root, rules) -> Result[VaultInventory]` calls the port and
     re-validates ordering, uniqueness, digestability and that no entry path is absolute.
   - `inventory_summary(inventory) -> dict[str, object]` returns counts only.
5. Add `tests/unit/test_safe_walk.py` and extend `tests/unit/test_safe_read.py`:
   - symlinked directory and file are reported, not followed;
   - FIFO/socket/device-like special file (use `os.mkfifo` in tmp) is skipped;
   - hard-linked file (`os.link`) is `multiply_linked_file`;
   - case-colliding names (`Note.md`/`note.md`) produce `case_collision` and both entries;
   - non-UTF-8 filename (create with `os.open(bytes)`) is skipped with `invalid_utf8_name`;
   - excluded dirs are pruned; `include_obsidian` only changes metadata inclusion;
   - `max_entries` truncation returns one bounded diagnostic;
   - hash limit: a file above `limit` returns `INVALID_ARGUMENT`; a file changed during
     hashing returns `IO_FAILURE` (use the existing `_after_pin` hook pattern or a
     barrier thread).
6. Add `tests/integration` coverage indirectly in Task 4; this task proves the walker.

### Required Interfaces and Contracts

- Every read is descriptor-relative and pinned; the walker fails closed if it cannot
  verify a target.
- Skipped unsafe entries remain visible in inventory with diagnostics; they are never
  silently dropped.
- No function in this task writes to the vault or to XDG.

### Requirement Evidence

- Original Request Required scope 1 and Linux security acceptance criteria.
- `docs/threat-model.md` T1/T2/T3/T8/T12; v1-01 `test_safe_read.py` behavior.

### Error Handling and Logging

- `Result` codes: `NOT_FOUND`, `UNSAFE_PATH`, `IO_FAILURE`, `INVALID_ARGUMENT`.
- Diagnostics are bounded and code-based; paths are relative. No source bytes, link
  targets or absolute paths enter stderr logs.

### Tests

- `.venv/bin/python -m pytest -q tests/unit/test_safe_walk.py tests/unit/test_safe_read.py`
- `.venv/bin/python -m mypy src/knot_base/runtime/safe_walk.py src/knot_base/runtime/safe_read.py src/knot_base/adapters/vault_scan.py`

### Acceptance Criteria

- A vault containing symlinks, a FIFO, a hard link, case collisions and non-UTF-8 names
  is fully inventoried without following or reading unsafe targets.
- Hashing respects the limit and detects concurrent modification.
- `read_regular`'s existing tests still pass unchanged except for additive cases.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_safe_walk.py tests/unit/test_safe_read.py`
- Expected: all pass; the fixture vault is unchanged after the run.

## Task 4: Deliver the vault inventory use case and inspect command

### Intent

Expose the inventory as a stable CLI operation and prove 100% read-only behavior. This is
the first user-visible v1-02 deliverable.

### Implementation Steps

1. Extend `src/knot_base/runtime/settings.py`:
   - `ALLOWED_TOP_LEVEL` stays `{"schema_version", "vault", "network"}`; accept
     `vault` keys `{"root", "exclude", "include_obsidian"}`.
   - Add `exclude: tuple[VaultRelativePath, ...] = ()` and `include_obsidian: bool = False`
     to `Settings`.
   - Validate `exclude` as a list of strings, at most `MAX_CONFIG_EXCLUDES`, each
     parseable as `VaultRelativePath`; reject absolute/traversal/non-list values with
     `INVALID_CONFIG`. Reject `.git` and `.obsidian` entries (use `include_obsidian`).
   - Preserve all parsed fields when `load_settings` overrides only `vault_root`.
     `settings_to_public` adds `exclude_count` and `include_obsidian` only.
2. Extend `src/knot_base/bootstrap.py` and `ports.py` wiring:
   - Add `inventory: VaultInventoryProvider | None = None` to `ReadAnalysisBundle` and
     `compose_read_analysis` (default `None`).
   - Update `tests/architecture/test_retrieval_boundaries.py`'s optional-default list to
     include `inventory`; keep the bundle free of `applier`/`verifier`/`gateway`.
3. Add `kb vault inspect` to `src/knot_base/cli.py`:
   - Parser shape: `kb vault inspect --vault ABSOLUTE_PATH [--json] [--verbose]
     [--include-obsidian]`.
   - Resolve settings via `discover(os.environ, Path.home())` then
     `load_settings(paths, args.vault)`; require a selected absolute root
     (`INVALID_ARGUMENT` when absent, `INVALID_CONFIG` when malformed).
    - Build `InventoryRules` from settings, obtain the inventory port from `bootstrap.py`,
      and call `scan_inventory`. Use a command-specific composition function if the
      existing read/analysis bundle would otherwise require unrelated providers.
   - Text output (stdout): `notes: N`, `attachments: N`, `metadata: N`,
     `ignored: N`, `diagnostics: N`, `git: <head-prefix|none> (<clean|dirty|unknown>)`,
     then `OK` or `FAILED (<CODE>)`. Never print absolute paths.
   - JSON output: `{"schema_version": 1, "ok": bool, "command": "vault_inspect",
     "stats": {...}, "diagnostics": [{"code","severity","path","start_byte","end_byte"}],
     "git": {"available","head","dirty"}, "error": null|public_error}` with sorted keys.
   - Exit with `exit_code_for(error.code)`; success is `0` even when findings exist.
   - Add `vault_inspect` to `SAFE_OPERATIONS`; emit `command_started`/`command_finished`
     with operation `vault_inspect` only under `--verbose`.
4. Add `tests/integration/test_vault_inspect_cli.py`:
   - copy `tests/fixtures/vault`, run `kb vault inspect --json` in-process via
     `knot_base.cli.main`, assert `ok`, note count, broken-link diagnostics absent until
     Task 14, and no absolute path substring in stdout;
   - hash every fixture file before and after, assert identical;
     - explicit root override with configured nested exclusions and `.obsidian` opt-in;
     - malformed config/exclude, missing vault, symlinked vault root and non-absolute
     `--vault` return the expected codes/exit statuses;
   - repeated runs return identical JSON except no timestamps (assert byte equality).
5. Add `tests/unit/test_runtime.py` cases for `vault.exclude` and
   `vault.include_obsidian`; keep unknown-key failure.

### Required Interfaces and Contracts

- `kb vault inspect` is read-only; it never creates XDG directories, cache files or Git
  locks. (Cache writes begin in Task 19.)
- Text output is a stable projection; JSON is the automation contract with
  `schema_version: 1`.
- Diagnostics are complete enough for a user to locate an issue, but public output never
  includes absolute paths or source text.

### Requirement Evidence

- Original Request Acceptance criteria 1 (100% read-only, repeatable manifest) and
  Required scope 1 (ignored folders, Markdown detection, UTF-8/case).
- `docs/threat-model.md` T2/T9; v1-01 `cli.py` projection pattern.

### Error Handling and Logging

- Missing root → `INVALID_ARGUMENT`; unsafe/missing path → `UNSAFE_PATH`/`NOT_FOUND`;
  I/O → `IO_FAILURE`; config → `INVALID_CONFIG`.
- Verbose logs contain only event/operation/count/error code fields; never paths, link
  targets or file bytes.

### Tests

- `.venv/bin/python -m pytest -q tests/integration/test_vault_inspect_cli.py tests/unit/test_runtime.py`

### Acceptance Criteria

- `kb vault inspect --json` succeeds offline on the fixture vault, prints no absolute
  path, and leaves every fixture byte unchanged across repeated runs.
- Invalid configurations and unsafe roots fail with the documented codes.

### Verification

- `.venv/bin/kb vault inspect --vault "$PWD/tests/fixtures/vault" --json`
- Expected: exit `0`, `"ok":true`, no `/home/` substring in stdout.
- `.venv/bin/python -m pytest -q tests/integration/test_vault_inspect_cli.py`

## Task 5: Extend the architecture guard for derived XDG stores

### Intent

Phases 3, 5 and 6 must persist derived artifacts, but v1-01's guard blocks every raw write
in the package. Add the narrowest possible exception now, before any storage code lands.

### Implementation Steps

1. In `tests/architecture/test_write_boundary.py`:
   - Add `if module.startswith("knot_base.adapters"): return ("knot_base.domain",
     "knot_base.ports", "knot_base.runtime", "knot_base.adapters")` to
     `_allowed_internal`. Adapters must not import `application` or `cli`.
   - Add `ALLOWED_DERIVED_WRITERS = {"knot_base.adapters.derived_store"}`.
   - Scope write violations: a `WRITE_METHODS`/`WRITE_FLAGS`/write-mode `open` finding is
     a violation unless `module in ALLOWED_DERIVED_WRITERS`. Keep dynamic-import,
     `eval`/`exec`/`compile`, permit-minting and writer-capability checks unchanged for
     every module, including the derived store.
   - Add negative assertions: a fake `knot_base.adapters.other` write still fails; a fake
     `knot_base.adapters.derived_store` import of `ChangeApplier` still fails.
2. Create `tests/architecture/test_derived_write_boundary.py`:
   - import `knot_base.adapters.derived_store` must not expose `ChangeApplier`,
     `ApprovalGateway`, `ApplyPermit` or a vault-root parameter;
    - the writer API accepts a guarded XDG directory capability and relative keys;
      only `bootstrap.py` may construct it, after checking separation from the selected
      vault using `runtime.paths.check_isolated` and guarded root acquisition;
   - AST check: `derived_store.py` does not import `knot_base.application`,
     `knot_base.cli` or `tests`.
3. Do not import or inspect the real `derived_store.py` until Task 12 creates it.
   At Task 5, use synthetic AST inputs for the boundary tests; Task 12 adds real-module
   and filesystem checks, including nested XDG paths, symlinked ancestors and root swaps.
4. Update `docs/architecture.md` "Layering" to state: adapters import inward; exactly one
   adapter (`derived_store`) may write, and only under XDG cache/data.

### Required Interfaces and Contracts

- The derived store is not a canonical writer. It must never receive a vault root,
  `ChangeSet`, `ApplyPermit` or approval capability.
- Any new writer module requires a deliberate test change; silent expansion is blocked.

### Requirement Evidence

- v1-01 `test_write_boundary.py` T7 mitigation; Original Request "no direct mutations of
  the actual Git Vault".
- `docs/vault-format.md` local-vs-canonical ownership.

### Error Handling and Logging

- Violations remain test failures with module/symbol names only; no file contents.

### Tests

- `.venv/bin/python -m pytest -q tests/architecture/test_write_boundary.py tests/architecture/test_derived_write_boundary.py`

### Acceptance Criteria

- The architecture suite passes with the narrow allowlist and fails for any other writer
  module, for adapter imports from `application`/`cli`, and for writer-capability imports
  in the derived store.

### Verification

- `.venv/bin/python -m pytest -q tests/architecture`
- Expected: all architecture tests pass; no product write exists yet.

## Phase Scope and Offline Demonstration

- **In scope:** retrofit record and gate, inventory/diagnostic contracts, guarded walker,
  `kb vault inspect`, derived-writer architecture guard.
- **Out of scope:** Markdown parsing, tree/manifest storage, link resolution, identity
  drafts, source import, retrieval, any canonical write.
- **Licensing:** no dependency is added or changed; the existing hash/license gate is not
  modified.
- **Small offline demonstration:** after Task 4, run
  `.venv/bin/kb vault inspect --vault "$PWD/tests/fixtures/vault" --json` twice and compare
  the two outputs; hash the fixture before/after. No network or cache file is required.

## Phase Performance and Security Boundaries

- Inventory is O(entries) with at most `MAX_INVENTORY_ENTRIES` entries, one hash pass per
  regular file bounded by `MAX_HASH_BYTES`, and no file loaded whole for hashing.
- Directory traversal depth is capped at `MAX_WALK_DEPTH`; diagnostics are capped at
  `MAX_DIAGNOSTICS_PER_RUN`; no symlink, special file or cross-device target is read.
- No network, no Git write, no vault write and no environment-dependent ordering. The
  derived-writer exception is limited to one module tested by the architecture suite.

## Phase Risks and Mitigations

- Risk: the `safe_read` refactor weakens v1-01's swap guarantees.
  Mitigation: keep `read_regular` behavior identical and run `tests/unit/test_safe_read.py`
  plus new concurrent-change cases before continuing.
- Risk: the walker accidentally follows a symlink through `os.scandir`.
  Mitigation: `O_NOFOLLOW` directory opens, `follow_symlinks=False` checks, explicit
  symlink tests and a root-device/inode recheck.
- Risk: the derived-writer exception becomes a general write bypass.
  Mitigation: one module name, AST negative tests and an API that cannot accept a vault
  root or approval capability.
- Risk: config changes accept unknown keys or absolute excludes.
  Mitigation: strict `_parse` tests and `VaultRelativePath` validation.

## Phase Completion Checklist

- Task 1 retrofit record exists with `CONDITIONAL PASS` and real command output.
- Inventory domain contracts, walker, use case and `kb vault inspect` pass their tests.
- Fixture bytes are unchanged after inventory runs.
- Architecture guard allows only `knot_base.adapters.derived_store`.
- `index.md` task checkboxes are updated immediately after verified completion.
