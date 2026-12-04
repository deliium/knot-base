# Phase 2: Linux runtime discovery and diagnostics

Plan: [index.md](index.md)\
Tasks: 4–6\
Depends on: Phase 1 / Tasks 1–3

## Objective

Run `kb doctor` offline, validate local settings and root identities, and produce stable results and redacted diagnostics with no vault or runtime writes.

## Current-Code Evidence

| Path | Evidence | Integration |
|---|---|---|
| `src/knot_base/cli.py` | Planned by Task 3: `main(argv)` | Register `doctor`; preserve version/help without reading config. |
| `.ai-factory/config.yaml` | Existing orchestration config | It does not configure a vault or network permission. |
| Repository root | No vault, local settings, or runtime files exist | Add sample configuration in Phase 4; never depend on cwd discovery. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/results.py`, `src/knot_base/diagnostics.py`, `tests/unit/test_diagnostics.py` | Create | Error taxonomy, results, time/ID-seamed safe logging. |
| `src/knot_base/domain/identity.py` | Create | Pure `VaultRelativePath` and `VaultFingerprint` values; extend in Phase 3. |
| `src/knot_base/runtime/settings.py`, `src/knot_base/runtime/paths.py`, `src/knot_base/runtime/safe_read.py`, `tests/unit/test_runtime.py`, `tests/unit/test_safe_read.py` | Create | Local config, path isolation and guarded reads, with no writer. |
| `src/knot_base/runtime/doctor.py`, `tests/integration/test_doctor.py` | Create | Read-only diagnostic use case and CLI assertions. |
| `src/knot_base/cli.py` | Modify | Thin argparse dispatch and output projection. |

## Task 4: Define results and redacted diagnostics

### Intent

Give CLI and future ACP/MCP/plugin callers equivalent structured results without coupling them to stdout or diagnostic internals.

### Implementation Steps

1. Define frozen `Ok[T](value, issues)`, `Err(error, issues)`, `Result[T] = Ok[T] | Err` and `Issue(code, severity, subject_ref)` in `domain/results.py`. `severity` is `info`, `warning`, `error` or `blocking`; blocking issues disallow submission to approval/apply, and warnings remain reviewable. `subject_ref` is typed and stays out of logs; serialize only explicitly public fields at each edge.
2. Add `Error(code, retryable, correlation_id)` and a fixed code-to-text map for public messages. Put the single numeric exit mapping in `cli.py`: `INVALID_ARGUMENT`/`INVALID_CONFIG`/`UNSAFE_PATH` (2); `UNAVAILABLE`/`POLICY_DENIED`/`APPROVAL_REQUIRED`/`APPROVAL_INVALID`/`NOT_FOUND` (3); `STALE_REVISION`/`IDENTITY_CONFLICT`/`DESTINATION_CONFLICT`/`RECOVERY_REQUIRED`/`BUSY` (4); `IO_FAILURE`/`INTERNAL`/`INSTALL_INVALID` (1). Success, including a diagnostic without a vault selection, is 0. Only transient `BUSY`, explicitly recoverable I/O and temporary service failures can be retryable; staleness requires a fresh proposal. Public JSON projects exactly `{"code":str,"retryable":bool,"correlation_id":str,"message":str}`; validate generated correlation IDs and never append underlying exceptions to the fixed message.
3. Create `Clock.now() -> datetime` (UTC aware) and `IdFactory.new() -> UUID` contracts in `diagnostics.py`; production uses UTC now and UUIDv4 from OS entropy, tests supply a scripted UTC clock and UUID sequence. Sort unordered results before presentation. Inject a per-invocation event sink with safe enum event/operation/error IDs, severity, generated request ID, validated timestamp and bounded counts/timing. Project safe fields before formatting; omit unknown fields instead of attempting to mask arbitrary free text. Do not add global mutable runtime state or daemon logging.

### Required Interfaces and Contracts

- CLI exit numbers are a projection of application codes; they are not domain values. API data never includes an exception, `errno` text, absolute path or transport credential. `Project`, review and search payloads are separate from structured logs.
- `--verbose` (on `doctor`) enables DEBUG; default INFO/WARN summaries are part of output, and logs go to stderr. Use UTF-8 and one deterministic JSON object per log line. Keep raw exception/traceback out even in DEBUG.

### Requirement Evidence

Original Request §6 and logging preferences; index rows on offline and untrusted input. Tests cover success/warning, clean denial, stale conflict and unexpected exception converted at the command boundary.

### Error Handling and Logging

Log `command_started`, `check_completed`, `command_finished` at DEBUG and `command_failed` at WARN for expected failure or ERROR for internal failure. Formatter failure cannot cause the command to disclose the failed record.

### Tests

`tests/unit/test_diagnostics.py`: fixed time and UUID yield exact JSON, invalid/unknown fields rejected, injected paths/passwords/prompts/ANSI/newlines absent in captured stderr across normal/error/verbose paths, and no duplicated handlers across invocations.

### Acceptance Criteria

API and CLI can recognize the same failure codes; no sensitive value leaks at any verbosity.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_diagnostics.py`; `.venv/bin/python -m mypy src/knot_base`.

## Task 5: Discover isolated XDG and vault paths

### Intent

Resolve per-checkout local runtime directories without conflating note identity and physical path identity.

### Implementation Steps

1. Start with failing tests. `paths.py::discover(env: Mapping[str, str], home: Path) -> Result[XdgPaths]` uses absolute nonempty `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, or `$HOME/.config`, `.cache`, `.local/share`, `.local/state`; ignore relative XDG overrides per spec. Require an absolute injected home. Under each base use `knot-base`; never create directories from discovery. Optional `XDG_RUNTIME_DIR` for later locks is accepted only if absolute, owned by current uid, mode 0700 and usable on the local filesystem. Otherwise reserve a private lock directory under data for a later owner; no world-shared fallback.
2. Read only `$XDG_CONFIG_HOME/knot-base/config.toml` (or default XDG config). Use `settings.py::load_settings(paths, vault_override: Path | None) -> Result[Settings]`, frozen schema `schema_version = 1`, optional `[vault] root` absolute path, optional `[network] allow_remote` boolean default false. Explicit `doctor --vault PATH` overrides configured root and must be absolute; no cwd, vault metadata or generic environment for credentials or remote grants. Fail on malformed UTF-8/TOML, unknown keys/schema/type, file over 64 KiB, or unsafe config (regular user-owned file, no group/world writes). An absent config is normal. `allow_remote=true` records local opt-in only; no I/O or remote adapter exists and later request-level consent is separate.
3. `paths.py::identify_vault` requires an existing absolute directory; canonicalize lexical aliases with `pathlib`, reject symlinks in supplied vault traversal and root, and pin the root directory for reads. Derive a local `VaultFingerprint` from SHA-256 over `b"knot-base:local-vault:v1\0" + os.fsencode(canonical_root)`. Use the full lowercase hex digest as a subdirectory under each XDG application base at `vaults/<fingerprint>`. Deliberately path-scoped: moved root/new clone → new disposable namespace; changed bytes at same root do not change fingerprint. Downstream cache reuse must independently verify canonical revision; apply must separately bind to root identity, change hashes and explicit approval. Never serialize fingerprint or device path in the vault. Refuse overlapping app runtime directories and vault tree, including would-be symlink redirects. User-owned XDG bases may themselves be deliberately redirected; validate the resolved location and require app-controlled descendants to be nonsymlink and private on access.
4. In `safe_read.py` introduce `read_regular(root_fd, path: VaultRelativePath, *, limit: int) -> Result[bytes]`. The checked constructor in `domain/identity.py` rejects empty segments, absolute paths, `.`, `..`, NUL, `\\`, invalid UTF-8 and `.git` components; `.knowledge` is reserved for a future typed metadata route. Open intermediate directories descriptor-relative with `O_DIRECTORY|O_NOFOLLOW`; pin the final target with `O_PATH|O_NOFOLLOW|O_CLOEXEC`. `fstat` the pinned descriptor before any data open: reject non-regular files (including final symlinks), different-device and multiply linked targets, and disallowed ownership/modes on the config route. Reopen only the verified descriptor through trusted Linux procfs (`/proc/self/fd/<fd>`) while retaining the pin; recheck device/inode/type and applicable permissions on the read descriptor. If procfs or the pin cannot be used, fail closed; do not reopen by original pathname. Use the same pin-before-data-open rule for config after resolving its trusted XDG base. Read at most `limit + 1`, keep raw bytes, check before/after metadata, and close descriptors on every exit.

### Required Interfaces and Contracts

- XDG data reserves local recovery records, queue and unapproved staging; cache reserves rebuildable indexes, model cache and derived intermediates; state reserves operational logs/audit. Later writers enforce mode 0700 directories and 0600 files plus owner checks. No canonical notes or original archive belong there.
- Descriptor-relative opens protect against symlink replacement between validation and open; document same-uid, active directory relocation, in-place concurrent modifications and same-device bind mounts as limits of a normal-user scaffold. Real writes require separate 05 review and safe filesystem/process assumptions.

### Requirement Evidence

Original Request §4, §5, §8. Index configuration/identity combination rows: unset roots, valid explicit root, invalid path, isolated second clone; no writes for any of them.

### Error Handling and Logging

Report absent settings as normal; distinguish `INVALID_CONFIG`, `UNSAFE_PATH`, `NOT_FOUND`, `STALE_REVISION` and `IO_FAILURE` without echoing contents or paths. DEBUG logs only bounded check IDs/status; no locally derived fingerprint.

### Tests

`tests/unit/test_runtime.py`: defaults vs absolute/relative env, two roots and moved root, input CWD independence, overlapping vault/runtime roots, symlinked app child, invalid permissions/config and explicit override. `tests/unit/test_safe_read.py`: property-based allowed/unallowed POSIX path segments; absolute/traversal, dangling and final/ancestor symlinks, symlink swap with deterministic barrier, FIFO, socket, hard link, ordinary file, changing bytes, oversized and exact-limit payload. Spy on the data-open boundary for special file rejection (use fake `fstat` for device mode; no privileged fixtures). Swap the name after pinning and verify no redirect; inject missing procfs and assert safe failure and descriptor cleanup. Parent and outside sentinel stay unchanged.

### Acceptance Criteria

Two checkouts have independent local namespaces with no persistent side effects; untrusted paths cannot reach files through symlink, traversal or disallowed file types; bounded UTF-8 config parse is fail closed.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_runtime.py tests/unit/test_safe_read.py`.

## Task 6: Deliver read-only doctor diagnostics

### Intent

Give the user an offline executable sanity check before vault scanners and providers exist.

### Implementation Steps

1. `runtime/doctor.py::inspect(env, home, vault_override, platform) -> DoctorReport` runs immutable ordered checks `python`, `linux`, `xdg`, `config`, `vault`, `network`, `fts5`. `DoctorReport` contains that tuple and its `Result[None]` outcome so a failure can retain the checks already performed. Inspect Python/platform, discover XDG, validate settings, then inspect vault selection. On the first failing check record its application error code and mark subsequent checks `skipped` with `NOT_RUN`; do not access config/paths on an unsupported platform. Absence of local config gives defaults. An unselected vault and unadopted FTS5 are `skipped` with `NO_VAULT_SELECTED` and `NOT_ADOPTED`. Never import SQLite, probe a Git remote or scan notes.
2. `cli.py` registers `kb doctor [--vault ABSOLUTE_PATH] [--json] [--verbose]`. Human stdout lists IDs/statuses and overall outcome. After successful argument parsing, structured stdout is exactly one UTF-8 object `{"schema_version":1,"ok":bool,"checks":[{"id":str,"status":str,"code":str|null}],"error":null|Error}`. `Error` is Task 4's exact public projection, `ok` is false if the outcome is `Err`, and statuses are `ok`, `skipped`, `failed`. Logs remain stderr; argparse syntax failure prints usage to stderr and emits no JSON.
3. Use injected environment and diagnostic sink per invocation. Do not create state directories, adjust permissions, run subprocesses, fetch updates or inspect note bytes. Network is `skipped` with `DISABLED` by default or `NOT_AVAILABLE` when opted in.

### Required Interfaces and Contracts

Share Task 4's projection: no vault selected → success/0; malformed config → `INVALID_CONFIG`/2; explicit relative override → `INVALID_ARGUMENT`/2; symlink/unsafe root → `UNSAFE_PATH`/2; selected root absent → `NOT_FOUND`/3; unsupported Linux or Python prerequisites → `UNAVAILABLE`/3; unexpected I/O failure → `IO_FAILURE`/1. A valid explicit override supersedes the configured location only after validating config syntax/schema. IDs/order are stable and never disclose paths. Missing `sqlite3` does not change successful foundation behavior.

### Requirement Evidence

Original Request §2, §4, §6 and offline acceptance. Cover no config, config without vault, valid vault with or without opt-in, and malformed config.

### Error Handling and Logging

Follow Task 4; no real vault/path on either JSON or text output, no DEBUG note scan, no network fallback.

### Tests

`tests/integration/test_doctor.py`: table-drive every outcome above through text/JSON; assert exact error keys, ordered check IDs/statuses and exit codes, stderr-only diagnostics and no JSON on syntax failure. Use isolated HOME/XDG, empty scratch vault and symlink-root fixtures, check unchanged before/after snapshots, and spy for no config read on an unsupported platform and no socket calls. Task 11 repeats the smoke with the rich specimen and an installed wheel.

### Acceptance Criteria

`kb doctor` and its JSON contract operate offline without creating directories or changing selected vault bytes. Reports explicitly distinguish unavailable future capabilities.

### Verification

`.venv/bin/python -m pytest -q tests/integration/test_doctor.py`; `HOME="$(mktemp -d)" .venv/bin/kb doctor --json` with XDG overrides unset; expect 0 and skipped optional capabilities.

## Phase scope, performance and security

- In scope: bounded diagnostics, local settings and read-side path rules. Out of scope: registration writes, bootstrap of a vault, Git subprocesses, TLS clients, SQLite probing and indexing.
- Discovery is independent of vault size; `doctor` must perform at most a bounded config read plus path/metadata checks. Guarded read complexity is proportional to path depth plus bounded bytes.
- Risks: hostile redirected paths and accidental log disclosure; guarded opens and whitelist-only serialization are tested before acceptance. Filesystem metadata checks do not make a cross-process snapshot for future apply.
- Offline demonstration: run `kb doctor --json` using an empty temporary home and then with an absolute scratch vault root; compare the two reports and the unchanged trees.

## Phase Completion Checklist

- Run acceptance commands and verify no dependency added by this phase.
- Update only the corresponding `index.md` checkboxes after verification.
