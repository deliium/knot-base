# v1 Release Readiness Evidence

This document is the revision-bound evidence ledger for the v1 release. It separates
local source gates from operator-run release qualification. `PASS` requires successful
execution and assertions; `FAIL` means an observed failure; `UNKNOWN` means unrun,
skipped-required, or unqualified provenance. A historical result never clears a new
revision.

## Pinned baseline

| Field | Value |
|---|---|
| Branch | `main` |
| Revision | `15cff4909d0f2c5f8a0f5ac88cd7f985d978af94` |
| Worktree | clean except the untracked plan bundle `.ai-factory/plans/v1-08-cli-sync-release-readiness/` |
| Interpreter | CPython 3.12.14 |
| Platform | Linux 6.18.66-1-lts x86_64 |
| Date recorded | 2026-12-08 |

The untracked plan bundle is planning input, not source. No tracked edits were present,
so the revision is the reviewed baseline for v1-08.

## Task 1 local gates

| Gate | Command | Result |
|---|---|---|
| Foundation contracts | targeted `pytest tests/architecture tests/unit/test_safe_read.py` | PASS — 43 passed |
| FTS5 capability | `.venv/bin/kb doctor --json` | PASS — `fts5` `ok` |
| Branch | `git symbolic-ref --short HEAD` | PASS — `main` |

The v1-01 retrofit verified-contract table remains the provenance for `NoteId`,
`StructuralNodeId`, `VaultRelativePath`, `ContentHash`, `SourceSpan`, `DocumentTree`,
`IndexFingerprint`, `ContextBudget` and `AdaptiveRetrievalPolicy`; each symbol was
re-checked against the pinned revision. The retrofit's historical `SQLite NOT_ADOPTED`
status is superseded by ADR 0009.

## Task 2 predecessor gates

| Gate | Command | Result |
|---|---|---|
| Full source suite | `.venv/bin/python -m pytest -q` | PASS — 839 passed, 2 skipped (release-only installed/FTS5-profile assertions) |
| v1-02 demo | `bash ci/check-v1-02.sh` | PASS |
| v1-03 demo | `bash ci/check-v1-03.sh` | PASS |
| v1-04 demo | `bash ci/check-v1-04.sh` | PASS |
| v1-05 demo | `bash ci/check-v1-05.sh` | PASS |
| v1-06 demo | `bash ci/check-v1-06.sh` | PASS |
| v1-07 demo | `bash ci/check-v1-07.sh` | PASS |
| Ruff lint | `.venv/bin/python -m ruff check src tests tools` | PASS |
| Ruff format | `.venv/bin/python -m ruff format --check src tests tools` | PASS — 305 files |
| Strict mypy | `.venv/bin/python -m mypy` | PASS — 112 source files |

All seven predecessor bundles and the linked handoffs are present. The v1-07
installed-eval smoke and `eval-evidence.json` producer described in
`.ai-factory/patches/2026-12-08-13.09.md` are included in `ci/check-linux.sh` on this
revision. Optional PDF/DOCX, unqualified model runtimes, external candidates and unrun
L2/L3 arms remain separate from required model-free behavior.

## Task 3 policy inputs

| Input | Status | Evidence |
|---|---|---|
| Official SQLite/FTS5 admission | PASS | ADR 0009 (`Accepted (owner decision)`, 2026-12-08) narrows ADR 0005; `.ai-factory/RULES.md` records it; `kb doctor --json` reports `fts5: ok` |
| Dependency gate unit behavior | PASS | `tests/unit/test_dependency_gate.py` — 15 passed |
| Artifact closure / wheelhouse | UNKNOWN | `KB_WHEELHOUSE` not provisioned; checker fails closed with `ARTIFACT_MISSING` |
| First-party `CC0-1.0` disposition | UNKNOWN | Unresolved; blocks a public OSI-release claim but not local source tests |
| Exact CPython/SQLite/Git/tooling provenance | UNKNOWN | Operator release evidence not yet assembled |

`tools/check_dependencies.py` refusing an absent wheelhouse is correct fail-closed
behavior, not a source failure. No new dependency or backend exception is introduced.

## Task 4 command surface

| Gate | Command | Result |
|---|---|---|
| Stable CLI/flag matrix and aliases | `pytest tests/integration/test_cli_v1.py` | PASS — 7 tests |
| Proposal list/show compatibility | `pytest tests/integration/test_cli_v1.py tests/integration/test_proposals_cli.py` | PASS — 9 tests |
| Ruff + strict mypy | `ruff check`, `ruff format --check`, `mypy` | PASS |

`kb init` selects an existing Git repository root, keeps XDG disjoint, previews with
`--dry-run`, is a no-op on re-selection, refuses a different selection, and writes only
`XDG_CONFIG_HOME/knot-base/config.toml` through the vetted no-clobber writer. Aliases
`vault scan`, `vault migrate-ids`, `source ingest`, `review`, and `lint` route to existing
handlers; legacy top-level `apply` routes through `proposals apply`. Proposal list pages
use a versioned opaque cursor bound to a worklist digest; malformed cursors are
`INVALID_ARGUMENT` and stale cursors restart explicitly.

## Task 5 live bindings

| Gate | Command | Result |
|---|---|---|
| Origin-aware live observation | `pytest tests/integration/test_identity_drafts_cli.py tests/integration/test_proposal_intake.py tests/integration/test_apply_recovery.py tests/architecture` | PASS — 34 tests |
| v1-06 offline demo | `bash ci/check-v1-06.sh` | PASS |

Review now derives compiler bindings from a freshly loaded knowledge/retrieval snapshot,
the current compatible index generation and the active compilation policy; identity
bindings from the identity scanner's inventory digest plus checkout/HEAD (draft-set
`base_git_head` is enforced); operator bindings from the independently recomputed
compatibility baseline. The final apply observation runs inside the held vault lease and
before the `APPLYING` transition. Reject now verifies the proposal digest.

## Task 6 rich workflow and repeat

| Gate | Command | Result |
|---|---|---|
| Rich stage → review → approve → apply → fresh-XDG repeat | `pytest tests/integration/test_cli_workflow.py` | PASS — 2 tests |
| Interrupted/refused approval leaves the vault byte-identical | same command | PASS |

The compiler now publishes typed, content-addressed lineage under canonical
`.knowledge/{sources,evidence,transformations,events}/`: a source anchor, one
`NoteAnchor` evidence record per logical output slot, a `TransformationMap`, and a
`ProvenanceEvent`. The records travel only inside the reviewed ChangeSet. A fresh-XDG
repeat matches the source note and the archived preimage, reuses prior output UUIDs,
suppresses already-materialized creates, and reports `no_changes` without rewriting the
source. The checkpoint namespace is `v2`, and retrieval readiness is rechecked before a
checkpoint is trusted. Malformed, stale or non-current lineage is ignored/refused rather
than treated as evidence; ambiguous slot claims return `IDENTITY_CONFLICT`.

## Phase 3 incremental HHKR

| Gate | Command | Result |
|---|---|---|
| Retrieval index parity, stale/corrupt/failure handling | `pytest tests/integration/test_retrieval_index.py` | PASS |
| Retrieval CLI and refresh | `pytest tests/integration/test_retrieval_cli.py tests/integration/test_cli_workflow.py` | PASS |
| Doctor index state (current / stale / missing) | `pytest tests/integration/test_doctor.py` | PASS — 14 tests |
| v1-04 demo | `bash ci/check-v1-04.sh` | PASS |

The index schema and format were bumped to `2` / `sqlite-fts5-v2`, so older readers are
explicitly stale. Feed ordering now uses logical keys (`note_id`, span, node id,
result type) instead of physical `rowid`. Incremental publication copies the live
database into an owned sibling, applies only changed note groups, enforces the unit and
byte caps, runs the FTS integrity check, revalidates the vault, and replaces the live
file under the exclusive index lock; a failure before replacement preserves the prior
file. Unchanged postings take a no-copy path. `kb index refresh` runs the same verified
orchestration and reports scanned/reused/changed groups and a rebuild reason. `kb doctor
--vault` reports `index` as `ok`, `INDEX_MISSING`, `INDEX_STALE`, or a typed failure.

## Phase 4 portable cache and sync

| Gate | Command | Result |
|---|---|---|
| Portable cache contract and store | `pytest tests/unit/test_portable_cache.py tests/property/test_portable_cache_properties.py` | PASS |
| Cache CLI, transfer and corruption fallback | `pytest tests/integration/test_cache_cli.py` | PASS — 4 tests |
| Read-only convergence observation | `pytest tests/integration/test_sync_verify.py` | PASS |
| Two independent clones | `pytest tests/integration/test_two_clone_workflow.py` | PASS |
| Offline v1-08 demo | `bash ci/check-v1-08.sh` | PASS |

The optional cache is disabled by default and requires an explicit private `main` Git
checkout plus a reviewed 64-hex scope ID. Objects are canonical `manifest.json` +
`payload.json` pairs; publication uses a staged directory and the no-replace rename
primitive, never `os.replace`. Mismatched, corrupt or absent objects are misses. GC is
dry-run only. `sync verify` observes `HEAD` versus the last locally observed
`refs/remotes/origin/main`, never fetches or mutates, and preserves `.git/index` bytes.

## Phase 5 installed artifact (local)

| Gate | Command | Result |
|---|---|---|
| Wheel build | `.venv/bin/python -m build --wheel --no-isolation` | PASS — `knot_base-0.1.0-py3-none-any.whl` |
| Wheel SHA-256 | `sha256sum` | `1f2abe8f958be17838d56501b6aaa84e9223bd36f56f6b4378e691aff536fb9d` |
| Installed runtime | CPython 3.12.14 venv, `pip install --no-index` | PASS |
| Installed demo | `KB_BIN=... KB_PYTHON=... bash ci/check-v1-08.sh` | PASS |

This is a local pinned install, not a reviewed wheelhouse or network-isolated host run.
Installed SBOM, both target distro families, exact runtime provenance and the
first-party `CC0-1.0` disposition remain **UNKNOWN** operator release gates.

## Release matrix

Populated by Phase 5. Rows stay `UNKNOWN` or `FAIL` until evidence exists; unrun optional
integrations are never promoted by an aggregate status.

| Area | Status | Evidence |
|---|---|---|
| Predecessor source gates (v1-01–07) | PASS (local) | 862 tests, 2 release-only skips; all seven demos pass |
| Policy and license inputs | PASS (local) / UNKNOWN (release) | ADR 0009 FTS5 admission; wheelhouse, SBOM and `CC0-1.0` disposition remain operator gates |
| Offline CLI authoring workflow | PASS (local) | Command surface, live bindings, rich apply and fresh-XDG repeat pass; installed evidence remains Phase 5 |
| Incremental HHKR refresh | PASS (local) | Index refresh, logical ranking and doctor index state pass; installed evidence remains Phase 5 |
| Portable cache and two-device Git convergence | PASS (local) | Cache contract/store/CLI/transfer and two-clone convergence pass |
| Installed artifact / reproduction | PASS (local) / UNKNOWN (qualified) | Local 3.12 wheel install and installed v1-08 demo; reviewed wheelhouse/namespace runs unrun |
| User docs and v2 boundary | PASS (local) | `docs/cli-and-sync.md`, README and architecture updated |
| SPDX/SBOM and dependency closure | UNKNOWN | Operator wheelhouse and installed SBOM not present |
