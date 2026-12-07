# v1-01 Existing Plan and Implementation Retrofit

Status: **CONDITIONAL PASS** (local gate) — recorded 2026-12-07.

This record reconciles the *implemented* v1-01 foundation with the contracts that
`v1-02-vault-source-ingestion` consumes. It is evidence, not a plan. Outputs below were
observed from the repository at the task-1 revision; nothing here is copied from the
earlier planning prompt.

## Scope

- v1-01 Tasks 1–18 plus the "Retrofit Amendment (2026-12-07)" and Phase 5 evidence table
  in `.ai-factory/plans/v1-01-project-foundation-architecture/index.md`.
- The "Numbered v1 Dependency Graph" in that index and `.ai-factory/ROADMAP.md` govern
  milestone numbering. They agree that v1-04 is the compiler and v1-05 owns
  review/apply/recovery.
- This record distinguishes shipped contracts from downstream ownership and from
  qualified release gates that were not run locally.
- Missing `AGENTS.md` and the first-party `CC0-1.0` release question are recorded as
  gaps, not silently resolved.

## Verified Contracts

| Contract | Evidence path/symbol | Result |
|---|---|---|
| `NoteId` is a canonical lowercase UUIDv4; `StructuralNodeId` is a separate `NewType` | `src/knot_base/domain/identity.py` — `NoteId`, `StructuralNodeId` | PASS |
| `VaultRelativePath` rejects absolute paths, `..`, NUL, backslash, `.git` and non-UTF-8 | `src/knot_base/domain/identity.py` — `VaultRelativePath` | PASS |
| `ContentHash` is 64 lowercase hex; `of_bytes` is SHA-256 | `src/knot_base/domain/identity.py` — `ContentHash` | PASS |
| `SourceSpan` is half-open over UTF-8 bytes with 1-based lines and 0-based columns; empty spans rejected | `src/knot_base/domain/structure.py` — `SourceSpan` | PASS |
| `DocumentTree` validates one document root, unique node ids, parent/child agreement, unique sibling ordinals and acyclicity | `src/knot_base/domain/structure.py` — `DocumentTree` | PASS |
| `derive_structural_node_id` includes note id, parent id, type, ordinal, heading path and content hash | `src/knot_base/domain/structure.py` — `derive_structural_node_id` | PASS |
| `DOCUMENT_SCHEMA_VERSION == 1`, `MAX_HEADING_DEPTH == 64`, `detect_newline_style` are present | `src/knot_base/domain/structure.py` | PASS |
| `AssetHash` is a sorted `(path, content_hash)` pair usable in manifests and fingerprints | `src/knot_base/domain/structure.py` — `AssetHash` | PASS |
| `IndexFingerprint` is equality-based and `INDEX_SCHEMA_VERSION == 1`; `is_stale` compares whole values | `src/knot_base/domain/indexes.py` | PASS |
| Read/analysis ports include `DocumentParser`, `VaultRepository`, `SourceStore`, `StructuralIndex` and no writer capability | `src/knot_base/ports.py` | PASS |
| Read/analysis, review and apply bundles are disjoint; only apply carries `ChangeApplier` | `src/knot_base/bootstrap.py`, `tests/architecture/test_write_boundary.py` | PASS |
| Guarded reads pin the target, reject symlink/special/multiply-linked/cross-device files and verify size/mtime after reading | `src/knot_base/runtime/safe_read.py` — `read_regular` | PASS |
| Vault root identification rejects symlinked paths and binds device/inode | `src/knot_base/runtime/paths.py` — `identify_vault` | PASS |
| Error taxonomy exposes `Result`/`Issue`/`Error` and stable codes including `STALE_REVISION`, `IDENTITY_CONFLICT`, `UNAVAILABLE` | `src/knot_base/domain/results.py` | PASS |
| Local configuration rejects unknown keys and non-absolute roots | `src/knot_base/runtime/settings.py` — `_parse` | PASS |
| Parser/retrieval interfaces cannot reach the canonical writer; optional HHKR components are absent by default | `tests/architecture/test_retrieval_boundaries.py`, `tests/architecture/test_port_typing.py` | PASS |

## Gate Results

Observed from the repository root on 2026-12-07:

```text
$ .venv/bin/python --version
Python 3.12.14

$ TMPDIR=/tmp/opencode .venv/bin/python -m pytest -q --basetemp=/tmp/opencode/kb-preflight
185 passed, 2 skipped in 3.98s

$ .venv/bin/python -m ruff check src tests tools
All checks passed!

$ .venv/bin/python -m ruff format --check src tests tools
52 files already formatted

$ .venv/bin/python -m mypy
Success: no issues found in 22 source files

$ .venv/bin/kb version
0.1.0

$ .venv/bin/kb doctor --json
{"checks":[{"code":null,"id":"python","status":"ok"},{"code":null,"id":"linux","status":"ok"},
{"code":null,"id":"xdg","status":"ok"},{"code":null,"id":"config","status":"ok"},
{"code":"NO_VAULT_SELECTED","id":"vault","status":"skipped"},
{"code":"DISABLED","id":"network","status":"skipped"},
{"code":"NOT_ADOPTED","id":"fts5","status":"skipped"}],"error":null,"ok":true,"schema_version":1}

$ git symbolic-ref --short HEAD
main

$ git status --porcelain=v1
?? .ai-factory/plans/v1-02-vault-source-ingestion/
```

The two skips are release-only assertions in `tests/integration/test_installed_cli.py`:
the installed-wheel check and the qualified no-SQLite interpreter check.

Shared `/tmp/opencode` teardown warning: pytest can fail in `pytest_unconfigure` when an
unrelated `garbage-*` directory exists in a shared base temp directory. The commands above
therefore use a dedicated `--basetemp`. This is an environment note; no repository code
was changed for it.

### Qualified gates

| Gate | Command | Result |
|---|---|---|
| Dependency artifacts | `tools/check_dependencies.py --phase artifacts --platform linux-x86_64-cpython312 --wheelhouse "$KB_WHEELHOUSE"` | **NOT RUN** — `KB_WHEELHOUSE` is not provisioned |
| Installed/network-isolated CI | `unshare --user --map-root-user --net -- bash ci/check-linux.sh linux-x86_64-cpython312 "$KB_WHEELHOUSE"` | **NOT RUN** — no operator wheelhouse; namespace run not attempted |

These are release-evidence gates, not local implementation gates. They are not claimed as
PASS.

## Gaps

- Operator wheelhouse and network-isolated CI were not available, so both qualified gates
  are **NOT RUN**.
- SQLite/FTS5 remains `NOT_ADOPTED` because of the public-domain/OSI policy conflict.
- The first-party `CC0-1.0` release question is unresolved.
- No repository-root or nested `AGENTS.md` exists. Structure maps live in
  `.ai-factory/ARCHITECTURE.md` and `docs/architecture.md` until `/aif` or `/aif-docs`
  introduces one.
- The requested `v1-01-existing-plan-and-implementation-retrofit.md` was absent before
  this task; this file is its replacement.

## v1-02 Readiness

**CONDITIONAL PASS.**

- Every contract named in the v1-02 preflight is present and matches the code.
- The local suite, Ruff (lint and format) and strict mypy pass.
- No contract mismatch was found, so v1-02 design may proceed to implementation.
- The two qualified gates above stay **NOT RUN** and block release evidence only.
- If a later task changes one of these contracts, this record must be updated with new
  command evidence before dependent work continues.
