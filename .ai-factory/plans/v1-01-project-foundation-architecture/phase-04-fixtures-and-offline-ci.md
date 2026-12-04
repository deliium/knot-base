# Phase 4: Portable specimens and offline verification

Plan: [index.md](index.md)\
Tasks: 10–12\
Depends on: Phase 3 / Tasks 7–9 and the Linux toolchain/runtime from Phases 1–2

## Objective

Provide a rich, redistributable Obsidian specimen, run the installed wheel through a clean no-network Linux workflow, and publish contributor and user instructions for the supported baseline.

## Current-Code Evidence

| Path | Evidence | Integration |
|---|---|---|
| `LICENSE`, `.gitignore` | Initial tracked artifacts | Preserve first-party licensing and ignore local CI/temp artifacts as appropriate. |
| `.ai-factory/config.yaml` | Git `main`, slug plans, no auto branch creation or push prompt | Validate against workflow docs and CI for the real project. |
| `tests/integration/test_contract_flow.py`, `src/knot_base/cli.py` | Planned Tasks 9 and 3/6 | Run a rich byte-preserving fixture through the test-only flow and smoke the wheel entrypoint. |
| Repository root | No committed user vault or CI | Add synthetic vault and runner at named new paths; no private corpus or existing CI to migrate. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `tests/fixtures/vault/`, `tests/fixtures/vault-manifest.json`, `tests/conftest.py`, `tests/integration/test_git_fixture.py` | Create | Rich specimen, immutable byte manifest, isolated main-only Git emulation. |
| `tests/integration/test_contract_flow.py` | Modify | Exercise real specimen bytes with controlled adapters. |
| `ci/check-linux.sh`, `ci/check-main.sh`, `ci/knot-base-ci.service`, `ci/knot-base-ci.timer` | Create | FOSS CI entrypoints and single local-main polling trigger. |
| `tests/integration/test_installed_cli.py`, `README.md`, `docs/development.md`, `docs/vault-format.md`, `docs/examples/config.toml` | Create | Installed artifact smoke tests, docs checkpoint and sample. |

## Task 10: Build representative portable vault fixtures

### Intent

Give later parsing, apply and sync plans a reproducible baseline for rich data fidelity, identity defects, mismatches and independent clones.

### Implementation Steps

1. Add `tests/fixtures/vault/Atlas.md`, `Topics/Measurements.md`, `.knowledge/README.md`, `.knowledge/policy.json`, `.knowledge/decisions/0001.json`, `.knowledge/relations/0001.json`, and `assets/specimen.png`. Use stable synthetic UUIDv4 values (e.g. `65f2f872-b9f1-4e31-81d1-51328562b089` and `cb65b527-e1a0-4717-ad71-0791a24870eb`) in note `id` YAML. Rich notes include unknown YAML property, alias, Unicode filename/link text or Unicode heading, YAML list/quotes, wiki alias/anchor and one known broken link, embed `![[assets/specimen.png]]`, escaped pipe/table with units, fenced Mermaid and code containing fake links, inline/block LaTeX, callout, anchored paragraph and citation with context. PNG and local materials must be original synthetic test content with recorded provenance; no downloaded fixture components.
2. Add an original byte specimen containing CRLF under `tests/fixtures/vault/.knowledge/originals/sha256/<digest>` and a matching `tests/fixtures/vault/.knowledge/sources/<synthetic-id>.json`; source manifest references immutable archived bytes by digest, media type, source namespace ID and a locator-to-output mapping. Use placeholder human-approved status in fixture data only; no operational approval tokens in portable metadata. Document data ownership in `docs/vault-format.md`: human-readable notes/attachments are canonical, `.knowledge/` reserved for portable approved policy, decisions, relations and original/source mappings (schema version and relative refs only). An original may be archived in vault if approved; if retained externally, record a portable nonsecret reference plus digest, and surface missing material on another device. No SQLite DB, live lock/queue, model, secret, draft, log, mutable job or absolute device path in Git. Optional immutable result Git backend is future and never authoritative.
3. Add `tests/fixtures/legacy/{MissingId,NonUuid,DuplicateA,DuplicateB}.md` separately. Generate unsafe relative/symlink artifacts dynamically under `tmp_path`. In `tests/fixtures/vault/.gitattributes`, set `* -text` for this byte-exact specimen; do not change the rest of the project's Git attributes. Record expected IDs, broken links, preserved structures and raw file hashes (including dot files, CRLF and binary) in `tests/fixtures/vault-manifest.json`. `tests/conftest.py` copies raw fixture bytes to private temp locations and provides deterministic env/tool helpers. Leave malformed Markdown separate from the valid specimen. Date only synthetic commits with test constants.
4. Set up a local synthetic bare remote by initializing a seed checkout and bare repository with initial `main` under `tmp_path`; make an initial local seed commit then populate bare `main` via `git --git-dir="$bare" fetch --no-tags "$seed" refs/heads/main:refs/heads/main` (local transport only). Clone two checkouts with `git clone --no-local --single-branch --branch main` from its absolute local path. Pin temp HOME/config, disable system/global Git config and system attributes, hooks and prompts, allow only `file` transport and no remotes outside the sandbox; capture subprocess output before projecting safe failures. Compare the full fixture path inventory and SHA-256 manifest against actual working-tree files in both clones (excluding `.git`), before and after diagnostics; verify CRLF original and PNG by raw bytes, independently of Git object IDs. Use `git for-each-ref refs/heads` and `git rev-parse HEAD` to verify exactly `main` in each, synthetic global config ignored and no pushes. Let plan 08 use the fixture for full divergence and sync behavior.

### Required Interfaces and Contracts

- Vault content has an ID-independent filename and stable link evidence; existing rich bytes round-trip as input, without requiring parser functionality in 01. Portable JSON records carry `schema_version: 1`; 02/03 are responsible for validating/rendering them against actual input, 05 applies writes.
- Fixture helpers return absolute scratch Paths and independent checkout namespaces. Checked-in seed contains no `.git`, SQLite or runtime state.

### Requirement Evidence

Original Request §5 and §10, note identity/provenance requirements, index canonical-versus-runtime row. This specimen becomes the representative actual repository artifact for installed doctor and contract integration after this phase creates it.

### Error Handling and Logging

Invalid fixture byte digest, missing Git program or failed synthetic command fails the test with fixture ID and safe exit status; no machine path, rendered content or raw environment in product logs. CI must report unavailable fixture prerequisites as failure.

### Tests

`tests/integration/test_git_fixture.py`: same seeded note UUID/raw bytes and commit in both clones, different local fingerprints, local-only remote, fixture bytes unchanged after diagnostics; reject network Git protocol in the helper. Rich-specimen fake flow tests one compiled proposal preserving attachment, table, diagram and citation refs; separate legacy fixtures produce predefined issue cases in fakes, not production parser claims.

### Acceptance Criteria

Known-good IDs, intentionally broken link, rich specimen, attachment and original hashes and legacy cases are covered. Two device-like checkouts work without network or changes to the project repository.

### Verification

`.venv/bin/python -m pytest -q tests/integration/test_git_fixture.py tests/integration/test_contract_flow.py`.

## Task 11: Run reproducible network-isolated Linux CI

### Intent

Use the same fully offline verification in Linux dev and CI, with no API keys or hosted service requirement.

### Implementation Steps

1. `ci/check-linux.sh <platform> <wheelhouse>` bootstraps an isolated scratch venv using Task 2's pre-install and post-install gates; pass `--sbom` for artifacts captured before project build. Use the operator-provisioned local wheelhouse, exact pins, `C.UTF-8`, `TZ=UTC`, fixed `SOURCE_DATE_EPOCH`, deterministic Hypothesis profile (`derandomize=True`, no persistent database) and a fresh scratch HOME. Start with a fresh allowlisted environment for the automated run: only qualified executable paths and documented runner/config variables, no inherited Python modules, Git overrides, package-index settings or credentials. Label the project wheel root explicitly if added to SBOM after build.
2. Run `python -m build --no-isolation --outdir "$dist"` and install the single fresh wheel `--no-deps --no-index` into the test venv. Record its SHA-256 and verify before the separate smoke install. Run Ruff lint/format, strict mypy over `src/knot_base tests/fakes.py`, and coverage via the test venv Python: `python -m slipcover --branch --fail-under 85 --source "$installed_package_dir" --json --out "$dist/coverage.json" -m pytest -q`. Derive `$installed_package_dir` from the venv's `purelib` path; verify `knot_base.__file__` is there, installed distribution metadata resolves `kb` to `knot_base.cli:main`, and module files match the fresh wheel's `RECORD`. Assert that origin again inside the pytest process; fail if the checkout supplies the package or coverage is empty. Report subprocess smoke results separately from in-process coverage.
3. In `tests/integration/test_installed_cli.py`, let the runner create a second fresh no-dev-deps venv, verify and install only that wheel, run help/version/doctor from outside checkout with unset XDG vars or dedicated scratch directories and no display setup. Assert matching installed origin/entry point, `sqlite3` is unavailable in the qualification run, no provider or audit data is created, `kb doctor --json` succeeds on empty home and fixture root, and the complete fixture byte inventory is unchanged. Assert no dev dependencies or test fakes ship and run `pip check` in the runtime venv. Check `socket.if_nameindex` in the isolated namespace: only loopback, no configured external network; also assert denial on the application boundary with socket spies. Use `unshare --user --map-root-user --net --` with the system's approved util-linux on an explicitly prepared runner; namespace unavailable is a failed CI prerequisite.
4. Treat `ci/check-main.sh` and the systemd files as installable templates. For a scheduled job the operator installs a reviewed launcher outside the checkout in a runner-controlled location; `ExecStart` references that copy by absolute path, never a script from the live tree. The launcher validates the configured local checkout is on `main`, resolves `refs/heads/main` once, exports that committed SHA via `git archive` and qualified `tar` into private scratch, and enters the network namespace before executing `ci/check-linux.sh` from the export. Record exact tested SHA/outcome and artifacts under operator local state (never in Git); lock against overlap, and never mark newer HEAD verified using earlier evidence. The optional timer runs every five minutes without remote Git operations. A manual rerun may recheck the same SHA.

### Required Interfaces and Contracts

- Baseline Linux release gates use a named approved release/platform closure for each qualified target. Check service tooling (Bash, Git, tar, util-linux, systemd and native/hermetic interpreter dependencies) in Task 2 before using it; lock hashes and artifact evidence describe builds, never host credentials. Build isolated by venv and OS network namespace, not by hidden network fetch.
- Wheel acceptance and CI do not publish or make a release; owner must resolve first-party licensing if making OSI-approved product claims.

### Requirement Evidence

Original Request §2, §7, §9 and offline/static/install acceptance. Index rows for installed mode, Git ownership and licensing evidence.

### Error Handling and Logging

Stop at failing gate; report platform key, verified commit, gate and numeric status; license reports only package/version and safe evidence failure. No credentials, hidden updater, tracebacks to user CLI, imported source contents or host-specific paths in committed records.

### Tests

The installed CLI smoke is part of the normal gate. Test missing/hash-mismatched wheel, checkout shadowing the installed package, failing namespace prerequisite, missing coverage data, license gate failure, and CLI portability in a new venv. In a disposable synthetic `main` checkout, replace the working-tree launcher and check script with test sentinels; confirm the scheduled invocation runs only the operator-installed launcher and the exported commit's check script. No silently skipped prerequisites.

### Acceptance Criteria

Each qualified Linux runner installs an audited wheel in a clean isolated environment; unit, property, architecture and integration tests plus static/lint and coverage gates pass offline. No mandatory SaaS CI.

### Verification

`unshare --user --map-root-user --net -- bash ci/check-linux.sh "$KB_PLATFORM" "$KB_WHEELHOUSE"` from trusted checkout, with absolute wheelhouse and qualified interpreter selected. Run on both designated Linux distributions; expect status 0 and SBOM, coverage and test evidence. On the configured runner, use `systemctl --user start knot-base-ci.service` and inspect test evidence for the exact exported `main` SHA; no Git writes are performed.

## Task 12: Publish usage and workflow documentation

### Intent

Make the offline baseline reproducible for a new contributor and keep later CLI scope clear.

### Implementation Steps

1. `README.md`: installed commands `kb --help`, `kb version`, `kb doctor [--vault ABSOLUTE_PATH] [--json] [--verbose]`, offline wheel install and link to docs. Explicitly mark proposed v1 commands `kb vault inspect`, `kb source stage`, `kb analyze`, `kb proposals list|show|review`, `kb apply`, `kb recover`, `kb index rebuild`, `kb search`, `kb sync status` as later plan surfaces, not current CLI guarantees; default reads offline and require approval for canonical changes.
2. `docs/development.md`: reproduce approved wheelhouse intake, build, static checks, CI namespace, fixture/test flow, IDE/tool independence, pinned-platform qualification, packaging/software version versus schema versions, safe logging and dependency obligations. Require local incremental commits on existing `main`; verify `git symbolic-ref --short HEAD`; no automatic push, branch, worktree or PR; Git remains on. Explain no automatic remote Git mutation and explicit user-controlled synchronization later.
3. Add `docs/examples/config.toml` with only schema and `allow_remote = false`; comment optional vault `root` with an illustrative placeholder, never a live path. Describe XDG destinations and clean uninstall; warn not to delete active recovery data in future releases. Cross-check `docs/vault-format.md`, ADRs and threat-model tests; satisfy mandatory `/aif-docs` checkpoint with these concrete pages.

### Required Interfaces and Contracts

- v1 ends at a functional safe CLI, v2 puts all end-user controls in Obsidian/plugin integration via application services; no separate visual editor, web app or mandatory app binary.
- Worked examples use test fixtures/clones or empty temporary homes; one command block with explicit environment prerequisites and expected output/status.

### Requirement Evidence

Original Request §1, §2, §5, §9 and documentation preference, with real config `.ai-factory/config.yaml#git-settings` and the installed binaries as verification.

### Error Handling and Logging

Document standard exit codes, `--verbose` behavior and redaction; sample output only stable anonymous check IDs.

### Tests

Run the exact documented quickstart from a clean checkout/scratch venv and confirm documented help matches installed CLI; automated smoke covers commands and fixture inputs.

### Acceptance Criteria

Fresh Linux CLI setup succeeds from an approved local wheelhouse following the supplied instructions; intended users can distinguish current commands and v1/v2 boundaries.

### Verification

Follow the README offline quickstart; run `git diff --check`, `git symbolic-ref --short HEAD` and `git status --short`; compare docs to the actual help.

## Phase scope, performance and security

- In scope: offline installation, CI, documentation, fixture and faked workflow. Out of scope: real multi-device sync, production writer, external APIs or databases, conversion and UI.
- Runner uses bounded file fixtures, one job at a time, rejected/unreviewed executables never sourced as CI code. Keep smoke run short and no background services inside the sandbox; report timings with reviewed baseline instead of claiming throughput on real vaults.
- Risks: CI can accidentally test checkout instead of wheel, use host secret configuration or require a network fallback; use fresh venv, sanitized env, artifact-origin assertions and mandatory namespace gate.
- Offline demonstration: run `unshare --user --map-root-user --net -- bash ci/check-linux.sh "$KB_PLATFORM" "$KB_WHEELHOUSE"` with the qualified wheelhouse; the installed CLI and fake fixture flow succeed with canonical bytes unchanged.

## Phase Completion Checklist

- Verify both Linux profiles, installed CLI, static checks, coverage, dependency report, approval boundary, fixture byte hashes and docs checkpoint.
- Update only `index.md` for task progress and record verified outcomes before the final local commit.
