# Phase 5: Linux release qualification

Plan: [index.md](index.md)  
Tasks: 13–15  
Depends on: Phase 4 / Task 12.

## Objective

Qualify the exact wheel and source distribution used by the offline workflow on Arch-derived and mainstream Linux, and document user-visible boundaries and the evidence required to call v1 ready.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `ci/check-main.sh`, `ci/check-linux.sh`, `tools/bootstrap-offline.sh` | Archive runner, loopback-only assertion, wheel install, 85% SlipCover and SPDX gate | Preserve isolation and qualified artifact tooling; current scratch evidence is discarded. |
| `requirements/platforms.json`, `requirements/{locks,licensing}/linux-x86_64-cpython312.*`, `pyproject.toml`, `LICENSE` | One qualified CPython/glibc profile, CLI entry point, zero runtime wheel deps, CC0 | Profile mentions target families, but does not prove executions; version/license decision belongs to owner. |
| `tests/integration/test_installed_cli.py` | Runtime-only env, entry point, package hash/origin assertions | Extend with offline receipt/demo identity and environment assertions. |
| `src/knot_base/application/evaluation.py`, `domain/eval_receipt.py`, `ci/check-v1-07.sh` | Runtime build identification, versioned receipts, existing eval demonstration | Archive source SHA may be absent in receipt; qualification must explicitly bind actual bytes. |
| `.ai-factory/patches/2026-12-08-13.09.md`, `ci/check-{linux,main}.sh` | v1-07 installed baseline eval smoke and schema-1 `eval-evidence.json` in the inspected staged changes | Reuse when present on the reviewed baseline. Currently copied to one fixed filename under `KB_EVIDENCE_DIR`; an output with no source SHA is diagnostic only. |

## Files to Change

| Path | Action | Responsibility |
|---|---|---|
| `ci/check-linux.sh`, `ci/check-main.sh`, `ci/check-v1-06.sh`, `ci/check-v1-08.sh` | Modify | Run installed demos, deterministic builds and retained evidence under qualified namespace. |
| `tools/release_evidence.py`, `tests/unit/test_release_evidence.py` | Create | Canonical qualification envelope, status validation, comparisons and path/privacy checks. |
| `tests/integration/test_installed_cli.py`, `tests/integration/test_eval_cli.py` | Modify | Verify installed build identity and binding of retained receipts. |
| `README.md`, `docs/{development,dependencies,architecture,vault-format,threat-model}.md`, `docs/examples/config.toml` | Modify | User-facing baseline and exact package/contract/policy references. |
| `docs/v1-cli.md`, `docs/sync-and-cache.md`, `docs/obsidian-integration.md`, `docs/release-readiness.md` | Create | Walkthrough, tradeoffs, future boundary, evidence matrix and risk register. |

## Task 13: Run the installed artifact and reproducibility gates

### Intent
Exercise releases through their real entry point and prevent accidental dependence on checkout source, local build cache, a network service or a daemon.

### Implementation Steps
1. Extend the existing archive / network namespace path. Require reviewed `KB_PYTHON` and `KB_WHEELHOUSE` for `linux-x86_64-cpython312`, actual OS provenance and real FTS5 SQL probe. Run dependency `artifacts` before installing and `installed --sbom` via current bootstrap. Keep zero Python runtime dependencies, review bundled/platform components, freeze locale, timezone, build epoch, path-independent archive member order, and build twice in different scratch paths.
2. Use `python -m build --no-isolation` for sdist and wheel under pinned tooling; build wheel from verified sdist and compare wheel SHA-256 and normalized archive contents for diagnostic attribution. Require identical bytes for repeated builds of each distributable under the same qualified profile; difference is `FAIL` until fixed, not normalized into a pass. Build no tools into the runtime wheel. Derive version assertions from canonical package metadata; preserve `0.1.0` unless separately authorized.
3. Install with `pip --no-index --no-deps` into fresh runtime venv from an absolute wheel; clear user Python/site config and run outside checkout. Assert entry point origin, package/RECORD hashes, `pip check`, no dev packages in runtime and only loopback networking. Keep type/lint, security regression suites and SlipCover 85% floor in the qualified tools venv. Use separate absolute tools `KB_PYTHON` versus installed CLI `KB_BIN` when the harness needs pytest; pass installed interpreter explicitly for CLI-only demos. Port `check-v1-06.sh` off checkout `.venv` using those controls and run 06, 07 and 08 through installed entry. Consume the existing installed `eval run --bundle … --subset smoke --suite baseline --json`/`eval report` pair and its `eval-evidence.json` once for release binding. If the approved baseline lacks that predecessor producer, Task 2 routes it to v1-07 before proceeding; do not build a parallel receipt or scoring path.
4. Run on one reviewed Arch-derived host and one Debian/Ubuntu-family host, x86_64/glibc, pinned CPython 3.12 profile. Support Python 3.12+ at runtime; list only tested minors/distros as qualified, and explicitly mark any host/namespace failure. Reuse existing shell, Git, Python and dependency tooling; no new runner dependency or hosted CI.

### Required Interfaces and Contracts
Runner takes absolute approved interpreter and wheelhouse; extends `ci/check-main.sh` to preserve source SHA provenance and export only explicit reports. Fresh HOME and XDG per run; no build input from network, pip cache, ambient module paths or credentials. Copy artifacts to owner-selected private output directory (existing disjoint safe path with no clobber), not repository runtime data.

### Requirement Evidence
Original Request Required 3/7 and HHKR 5; `docs/dependencies.md`; platform ledger, artifact/installed phases and `ci/check-linux.sh`.

### Error Handling and Logging
`INFO` profile/gate and code; `ERROR` namespace, package origin, mismatch, unbound result or license. Keep bounded tests and per-host aggregate duration, artifact sizes/coverage; do not retain raw command stderr or host paths in public evidence.

### Tests
Extend `tests/integration/test_installed_cli.py` for archive identity, two-build repeatability, wheel-only installed demos, optional providers disabled and real FTS5. Use existing dependency checker tests for unreviewed/faulty wheels and tests with disallowed imports.

### Acceptance Criteria
Both host runs complete offline, artifacts reproduce, all installed gates and demos pass with source/wheel identity explicit.

### Verification
`KB_PYTHON="$KB_PYTHON" KB_EXPECT_FTS5=1 unshare --user --map-root-user --net -- bash ci/check-linux.sh linux-x86_64-cpython312 "$KB_WHEELHOUSE"` per host; `bash ci/check-main.sh` in its documented operator environment.

## Task 14: Publish user workflows and future UI boundary

### Intent
Make v1 usable with plain Obsidian files and document where future controls can attach.

### Implementation Steps
1. Run the mandatory `/aif-docs` checkpoint. Add lean README links, x86_64/offline wheel verification + pip/venv install instructions for Arch-derived and mainstream hosts, exact SRE-free quickstart and known limitations. Include sample commands from the Phase 4 installed demo, reviewed UUID migration, byte-preserving refactor and human TTY approval, rollback/finalize and index rebuild; show canonical/user edits and archives separately from derived caches.
2. Document single-writer recommendation, explicit pull before review, no automatic Git behavior, local comparison caveat, conflict resolution by operator, XDG recovery, readonly cache inspection and dry-run GC, opt-in private scope settings and tradeoffs. Explain retention in Git history and sensitivities of fingerprints. Include what is portable to Obsidian without Knot Base.
3. Add `docs/obsidian-integration.md`: v2 interactions all in Obsidian, possible existing/community plugin surfaces (Agent Client/Sediment concepts as unqualified references), documented typed use-case/result and consent capabilities mapping for future ACP/MCP/HTTP. v1 commits only tested JSON/port contracts; no server, plugin dependency, external transport or permission delegation.
4. Update threat model with cache malicious/mismatched metadata, divergence/stale approval, cross-root XDG/symlink, prompt injection, retained evidence, operator concurrency and namespace/packaging risks. Cite tests and residual risks; document actual local embedding support limits and external LLM opt-in/redacted behavior. Replace historical SQLite-less CI guidance and correct current numbering/status in user docs without editing historical retrofit evidence.

### Required Interfaces and Contracts
Examples use shell variables, POSIX/Linux paths as inputs without machine-specific values, no private source content. Help is the authority for option names, schemas and stable subset; explain `UNAVAILABLE`, blocked eval/candidate status, positive cost unsupported and unknown qualification.

### Requirement Evidence
Original Request Required 8–10, HHKR 6/7 and project sovereignty policy. Validate walkthrough against installed demo instead of guessing flags.

### Error Handling and Logging
Document actionable error codes and next steps, success/failure on installed examples, and redacted safe output. No dependency admission or performance claims.

### Tests
Run the exact walkthrough against each distro fixture via `bash ci/check-v1-08.sh`; vet read-only pure-Obsidian compatibility using Markdown/asset fixture comparison (no required GUI); any manual Obsidian observation is recorded separately if done.

### Acceptance Criteria
Someone can install, complete the demo and read captured Markdown using documented steps; known limitations, licensing and future UI boundaries are visible.

### Verification
Compare every stable route with installed `kb … --help`; review docs for hardcoded absolute paths, unintended write semantics and unsupported claims.

## Task 15: Enforce the release evidence matrix

### Intent
Make release readiness a reproducible gate backed by observed evidence, never an unqualified declaration.

### Implementation Steps
1. Add `tools/release_evidence.py` to consume the existing v1-07 schema-1 eval evidence and verified report, and write the encompassing v1-08 qualification envelope. Cross-check source SHA from the trusted archive runner and archive SHA-256 computed over the tar bytes actually extracted, wheel hash, independently recomputed installed package digest using the v1-07 algorithm over RECORD-verified files, corpus manifest hash, run ID, report/receipt digests and required outcome. Retain sdist hash, dependency SPDX digest, command/gate IDs, host profile, isolation flags, assertions and reasons. Missing/zero source SHA or unbound wheel, package or receipt evidence cannot pass. Preserve v1-07 receipt and consumer schema compatibility.
2. Publish each host run under the private evidence root as `<source-sha>/<host-profile>/<qualification-run-id>/`; validate identifiers and refuse overlap with source, vault, cache and XDG. Stage one complete bundle on the same filesystem and publish atomically without clobbering an existing run. Keep platform-profile and host-family dimensions distinct, so two hosts using the same Python platform lock do not overwrite or stand in for each other. A mutable `last-run.json` may remain an operational pointer but cannot qualify a release.
3. Populate `docs/release-readiness.md` with exact safe evidence references, dates, test commands, known bugs/limitations, risk owners and residual judgements. Use required rows below independently per profile. Require explicit first-party licensing/version/distribution disposition before any public claim; no automatic tagging/publishing.
4. Gate `ready` on every required row `PASS` for same selected source and independently qualified artifacts on both hosts. Reject incomplete, mismatched or unverified evidence; use `UNKNOWN` for missing/skipped/unqualified, `FAIL` for observed error. Optional measurements remain `UNKNOWN` / `NOT TESTED` with reason, and are never relied on.

### Required Interfaces and Contracts

| Required release row | Minimum evidence |
|---|---|
| HHKR L0/L1 | Native FTS5, typed graph, exact source evidence, bounded context, stale refusal, changed-input refresh and clean rebuild parity; offline baseline receipt bound to installed artifact. |
| Provenance / losslessness / compatibility | Atlas archive and protected content exactness, link/attachment checks, UUID continuity/migration, plain Markdown and original vault compatibility and human-review limitations. |
| ChangeSet safety and recovery | Real TTY flow, digest/revision/checkout refusals, crash/retry/rollback/finalize including MOVE/ARCHIVE, no canonical changes on failure, evaluation safety smoke. |
| Cross-device and optional cache mechanism | Required two-clone tests with cache on/off, divergence, delayed pull, no mutating Git commands by product, independent rebuild and cache poisoning/mismatch fallback. |
| Licensing / security | Installed and artifact closure, SPDX/obligations, platform runtime audit, approvals for policy/first-party licensing, no network or path escapes, privacy tests. |
| Linux install / reproducibility | Arch-derived and mainstream profile reports, qualified interpreters/FTS5, artifact byte parity, installed CLI, coverage, Ruff/mypy and reproducible demos. |
| Optional capability evidence (not required) | Real local dense, L2/L3, external LLMs and comparison candidates; no `PASS` without separate admission and actual run. |

### Requirement Evidence
Original Request Required 7/10 and HHKR 7; `ci/check-main.sh`, `docs/evaluation.md`, `docs/dependencies.md`. Bind rows to exact executable/fixtures; skipped optional tests never lift a required row.

### Error Handling and Logging
`INFO` verified gate/status counters; `WARN` missing evidence, `ERROR` invalid signature-of-input (hash mismatch), failed gate or version overlap. Never store machine paths, stdout containing private evidence, raw env, cached inputs or credentials in a publishable artifact.

### Tests
`tests/unit/test_release_evidence.py` checks status lattice, mismatched SHA/package/corpus/report, absent evidence, blocking required failures, output overlap and safe output. Exercise two runs for the same SHA on distinct host families plus a repeated run on one family; all three remain independently addressable and reuse of an existing run ID cannot replace evidence. Extend existing installed assertions for the reused receipt binding while old source receipt projections still read.

### Acceptance Criteria
Release matrix contains observed outcomes and blocks when evidence is missing or red; optional claims and human judgment limits remain explicit.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_release_evidence.py tests/integration/test_installed_cli.py tests/integration/test_eval_cli.py`; replay the qualified evidence validation on both host output directories and assert one intentionally missing gate makes readiness false.

## Phase Risks and Mitigations
- Scope is packaging qualification, docs and evidence, without new build providers, product services or a public release. Bound artifact tests and output; keep evidence out of vault/cache repos; license qualification is mandatory.
- Demo: fresh venv from the retained wheel, no network interfaces besides `lo`, `kb doctor`, Atlas workflow and portable-cache two-clone smoke, then qualified eval receipt with matching package hashes.

## Phase Completion Checklist
- Mandatory docs checkpoint complete; only observed runs populate matrix, and any required failure or unknown still blocks release.
- Update manifest after verification; roadmap completion requires the linked milestone's actual acceptance.
