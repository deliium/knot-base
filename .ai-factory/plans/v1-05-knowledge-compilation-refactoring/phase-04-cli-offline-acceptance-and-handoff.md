# Phase 4: CLI, offline acceptance and handoff

Plan: [index.md](index.md)  
Tasks: 10–12  
Depends on: Phase 3 / Tasks 7–9 and Phase 2 / Task 6

## Objective

Deliver a normal `kb` workflow for preview, staging, resuming and inspecting drafts; prove the rich refactor and no-vault-write guarantee offline.

## Current-Code Evidence

| Path | Symbols / fixture | Use |
|---|---|---|
| `pyproject.toml`, `src/knot_base/cli.py` | `kb = knot_base.cli:main`, `build_parser`, `_dispatch`, `_resolve_root`, `_finish_error`, `_run_search` | Existing argparse registration, typed read flow and redacted error projection. |
| `src/knot_base/bootstrap.py`, `adapters/git_probe.py` | `compose_*`, `RuntimeGitProbe` | Sole composition and read-only actual Git state; no compiler/proposal implementation today. |
| `tests/fixtures/rich-vault`, `tests/fixtures/knowledge-vault`, `tests/retrieval_support.py` | Existing checked-in fixtures and view helpers | Test representative upstream artifacts, not just new isolated mocks. |
| `ci/check-v1-04.sh`, `ci/check-linux.sh`, `tests/integration/test_installed_cli.py` | Per-milestone demonstration; qualified release and network namespace runner | Baseline offline shell demo and separate installed-release verification. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/cli.py`, `src/knot_base/bootstrap.py`, `src/knot_base/application/compiler.py` | modify / create | App orchestration and capability-minimal argparse composition. |
| `tests/integration/test_compiler_cli.py`, `tests/fixtures/compiler-vault/`, `ci/check-v1-05.sh` | create | Reproducible synthetic rich article acceptance on Linux. |
| `tests/integration/test_installed_cli.py`, `tests/architecture/test_write_boundary.py`, `tests/architecture/test_retrieval_boundaries.py` | modify | Installed CLI and absence of canonical write/approval capability; constrain authorized HTTP edge. |
| `docs/compiler.md`, `docs/architecture.md`, `docs/threat-model.md`, `docs/development.md`, `docs/dependencies.md`, `README.md`, `docs/v1-05-v1-06-handoff.md` | create / modify through `/aif-docs` | User flow, security/performance/qualification decisions and precise consumer contract. |

## Task 10: Expose compile CLI

### Intent
Make draft-only compilation available through the installed CLI, with distinguishable offline and provider flows.

### Implementation Steps
1. Add `application/compiler.py` with `preview`, `stage` and `show` orchestrating Tasks 2–9. Add `compose_compiler` in `bootstrap.py` with the same pinned `KnowledgeReadSession` → `load_knowledge_snapshot(..., retrieval=True)` → `build_retrieval_snapshot` flow as `_run_search`. Compose a current read-only retrieval index, existing parser/source adapter/Git probe and constrained cache/draft stores. Keep approved policy/asset checks in the application, CLI only parses/prints. Reuse the actual Git HEAD and rules/selection inputs; concretely hash the normalized versioned compilation policy (limits/identity/link/classification settings plus effective vault inventory rule digest), independent of report hash and mutable logs.
2. Register `kb compile preview|stage [--vault ABS] (--note UUID [--identity continue|archive] | --source SOURCE_ID) [--graph] [--provider offline|openai-local|deepseek] [--synthetic] [--json]`; `--identity` defaults to `continue` and is valid only with `--note`. `--synthetic` is a bound provenance label with no permission or transport effects. `stage` adds repeatable `--consent HASH` (one per authorized attempt) and `--resume`. Register `kb compile show --proposal ID --version N [--vault ABS] [--json]`; with `--json`, offer mutually exclusive selectors `--report` and `--note UUID`. Reject other flag combinations. Stage and resume share idempotent keys and perform no background retry of a failed queue.
3. Offline preview inspects/freezes and estimates cost without doing staged work. Only explicit inference preview gathers the bounded context needed for the first-attempt/retry digests. Neither path invokes a provider. Use Task 3's existing-root reader for preview, staged-source reads and show; never call `compose_data_store` or create/chmod a store root or lock directory on a read path. FTS may acquire its existing read-only generation lock; never create or rebuild the index implicitly. Delay writable XDG composition until selection, config, input and required provider consent have been validated. Show never invokes a provider or rebuilds the index.
4. Show's default JSON reports the verified version/digests, operation targets and kinds, note UUIDs and roles, warning counts and `applicability: current | stale | unknown` separate from successful historical inspection. `--report --json` returns the complete bound coverage, link/asset manifest and dispositions within the existing report limit; `--note UUID --json` returns one verified UTF-8 Markdown target with its path, role and content hash, including a frozen archive preview when selected. Serve bytes from the version's blob keys only, never from live files or an arbitrary output path. Check declared byte lengths and hashes before emitting JSON; no partial stdout on corruption. Recheck applicability when the required observations are available, leaving historical payloads immutable even when stale.
5. Preserve exit codes: `0` successful preview/staged/no-op/show; `2` malformed inputs/config; `3` capability/consent/not-found refusal; `4` stale/conflict/busy/coverage block; `1` I/O/uncertain publication/corrupt draft; `130` interrupted with no published partial draft. Structured JSON v1 includes `status`, `synthetic`, `revision`, `generation`, `coverage` and proposal ID/version/digest when available. Preview exposes source/span scope, redaction counts, budget and digests but no raw prompt/secret; blocked stage emits bounded diagnostics without an actionable version. Default text output summarizes review status; note and full report content require the explicit JSON selectors.

### Required Interfaces and Contracts
Normal CLI dispatch must pass only compile/read capabilities; never obtain `ReviewBundle`, `ApplyBundle`, permit or production writer. Provider adapter only selected explicitly; config alone does not make a call. Existing CLI flags, error JSON and commands remain compatible. No compiler command shells out; reuse existing read-only Git probe, with no invocation of Git mutations.

### Requirement Evidence
Original Request → Required Scope 1/2/7/8 and Linux CLI v1/acceptance; ADR 0004; index C1–C7.

### Error Handling and Logging
Reuse `_finish_error` and diagnostics; keep JSON on stdout and verbose redacted status/timing on stderr. `NO_EVIDENCE` is not `STALE_REVISION`; give explicit `kb index build` guidance for required missing/stale index. Cancel cleans worker and lock, keeping verified checkpoints only.

### Tests
`tests/integration/test_compiler_cli.py` covers default network absence, preview/show with missing and unsafe XDG roots (no mkdir/chmod), first-attempt versus retry consent, interrupted staging, malformed selector combinations, stale historical show, and corrupt/missing note and report blobs. Test that review content comes from the bound version even if the live file changed. `tests/integration/test_installed_cli.py` adds `kb compile --help` to installed smoke.

### Acceptance Criteria
An installed `kb` can preview, stage, resume and show via its normal entry point on `main` using a scratch vault, and no route writes canonical content.

### Verification
`.venv/bin/kb compile --help`; `.venv/bin/python -m pytest -q tests/integration/test_compiler_cli.py tests/integration/test_installed_cli.py`; expected: local passes and only existing release-only skips.

## Task 11: Prove offline rich refactoring

### Intent
Exercise the complete workflow on checkable fixtures, including protected content and adverse cases.

### Implementation Steps
1. Add `tests/fixtures/compiler-vault/`: a UTF-8 RU/EN article with two alignment-bearing numeric comparison tables (include `0`, units and decimals), local hashed diagram and caption/alt, formula, fenced code and Mermaid, callout, procedural order, footnotes/citations and obsolete anchor; an overlapping UUID concept and inbound note, contradictory dated observations and stored hypothesis. Add scratch variants of an opaque attachment, missing asset and malicious prompt text. Record expected original hashes and input→output span/cell assertions in integration tests; don't require golden production UUIDs.
2. Build a scratch Git checkout with fixed fixture author/date, one fixture commit on `main` and isolated HOME/XDG. Add `ci/check-v1-05.sh`, patterned after `ci/check-v1-04.sh`, using installed `kb`, Git, shell and stdlib. Build the index explicitly, run `preview`, `stage`, `show --report --json` and `show --note UUID --json` for each affected note, then resume. Assert equivalent proposal digest/version/UUIDs, protected content/coverage, and unchanged vault hashes/Git state. Mark demo origin via `--synthetic` on preview/stage; show uses the persisted label. Read outputs through the public CLI rather than inspecting cache filenames or importing the draft codec. Offline CLI uses Task 5; only integration injects a fake inference provider.
3. In integration, reparse only staged output in a virtual inventory and check note roles, link migrations, exact original blob and numeric cell/asset hashes, complete maps and all five decisions. Run real `kb source import` for a Markdown file with an explicit vault-relative asset and a plain-text file with markup-like content; feed the returned IDs into `compile stage --source` and verify report/note output, original bytes and literal rendering. Cover a staged source with an unresolved asset. Modify one protected block in scratch, rebuild the index, and show dependent checkpoints are regenerated while unrelated grounded stages can be reused. Verify unsupported coverage, stale index, in-flight mutation, unresolved unique content and provider timeout/malformed JSON. In separate scratch runs exercise existing `rich-vault` with its Atlas manifest and `knowledge-vault` nonqualifying evidence.
4. Prove no vault writes at two levels: architecture assertions over imports, raw writes, subprocess/network capability and `ChangeApplier`/permit use, plus scratch integration byte hashes and `git status` before/after. TDD the critical boundaries, preserving the existing whitelist for Git and restricting any multiprocessing/HTTP capability to the optional adapter. Use count-based performance assertions for queries, provider calls, cache reuse and maximum staged bytes; record warm/cold elapsed time for the small fixture as observation, not a machine-specific threshold.

### Required Interfaces and Contracts
`bash ci/check-v1-05.sh` runs default offline without credentials, manual steps or model downloads. Use `$KB_BIN`/interpreter override consistent with previous demos. Scope any scratch fixture commits strictly to the temporary vault, not the Knot Base working tree.

### Requirement Evidence
Original Request → Additional acceptance checks, Required Scope 8–9, Acceptance criteria; index C1–C7.

### Error Handling and Logging
The demo fails on wrong digest/coverage/exit/writes and prints concise category names only; fixtures are synthetic even when their drafting operations are real. Architecture tests must fail for network reachable from offline compile or canonical writes reachable from any compiler path.

### Tests
Run `.venv/bin/python -m pytest -q tests/integration/test_compiler_cli.py tests/architecture tests/property/test_compiler_lineage.py`; run the standalone demo with `.venv/bin` on `PATH`; use the real v1-04 index and parser, not a mocked CLI.

### Acceptance Criteria
Rich bilingual draft produces a cohesive overview plus linked concept/reference notes with exact table/image/code/math/Mermaid/citation preservation, traceability, fresh or stable IDs as appropriate, and a visible no-loss-data check that refuses to assert semantic equivalence.

### Verification
`PATH="$PWD/.venv/bin:$PATH" bash ci/check-v1-05.sh`; expected: `v1-05 offline demonstration: OK`. `bash ci/check-v1-04.sh` still passes.

## Task 12: Document reviewer handoff

### Intent
Make the feature explainable to users and give v1-06 exact integrity and ownership contracts.

### Implementation Steps
1. Run the mandatory `/aif-docs` checkpoint. Document preview/stage/resume and the two show selectors, per-attempt consent and its redaction limits, XDG locations versus vault authority, evidence/origin distinctions, indexing, retention, no-op/block/stale responses and exit codes in `docs/compiler.md`. Explain how to inspect a historical draft after the vault changed and retry after an uncertain publication. Link from README and update relevant architecture, threat, development and dependency sections. Document UUID/archive choices and budgets without claims of semantic proof.
2. In `docs/v1-05-v1-06-handoff.md` specify the exact report/draft digest binding, blob resolver integrity, version, checkout and policy preconditions, mandatory review of content/links/assets/loss report, handling of pending live-anchor migrations, and canonical writes/backup/journal/revalidation/recovery explicitly owned by v1-06. Include actual gates run and statuses. No roadmap or predecessor edits are needed to implement the CLI; record the numbering discrepancy for roadmap ownership.
3. Document conceptual comparison from the index without copying external code or declaring those tools qualified. Record no added packages, verified CPython/TLS/FOSS evidence, existing official FTS5 exception, and maintenance/license compatibility check. Any future runtime/model/library candidate requires SPDX/provenance, exact hash and full closure with lock/SBOM/qualified gates before admission. Do not imply Apache/PSF licensing covers hosted services or model weights. Keep first-party CC0 decision separate from dependency qualification.
4. Record local gates and separate operator evidence. Before a release claim run `tools/check_dependencies.py --phase artifacts --platform linux-x86_64-cpython312 --wheelhouse "$KB_WHEELHOUSE"` via the qualified interpreter and `unshare --user --map-root-user --net -- bash ci/check-linux.sh linux-x86_64-cpython312 "$KB_WHEELHOUSE"` per `ci/check-linux.sh`; if unavailable record `NOT RUN`, no release-ready claim. Keep Air-gapped/Linux architecture and no GUI.

### Required Interfaces and Contracts
User docs match implemented CLI. v1-06 accepts a compiled result only with complete resolved report/blob checks and human approval of exact digest/checkout/revision; a bare ChangeSet copy or mutable staging pointer is not the handoff.

### Requirement Evidence
Original Request → Dependencies, HHKR Ownership, Required Scope 2/7/10, v1/v2 and license boundaries; ADR 0003/0004/0005/0009; index C1–C7.

### Error Handling and Logging
Document stable failure and fallback categories and intentional absence of sensitive diagnostic payloads. Include proof only for commands actually run; separate local release-only skips.

### Tests
Run the full pytest suite and standalone demos; validate documented examples in scratch. Keep provider tests fake/in-process harness or isolated worker only, with no hosted dependency. Confirm review-facing docs name both blocked and unverifiable semantics.

### Acceptance Criteria
Docs checkpoint complete, operator can reproduce the offline demo, and v1-06 has a clear contract for a future approved application without touching v1-05's draft boundary.

### Verification
`.venv/bin/python -m pytest -q`; `.venv/bin/python -m ruff check src tests tools`; `.venv/bin/python -m ruff format --check src tests tools`; `.venv/bin/python -m mypy`; `bash ci/check-v1-02.sh`, `bash ci/check-v1-03.sh`, `bash ci/check-v1-04.sh`, and `PATH="$PWD/.venv/bin:$PATH" bash ci/check-v1-05.sh`. Expected: local gates all pass; qualification evidence reported separately.

## Phase Risks and Mitigations

- A passing fixture is not proof of preservation for private corpora. Explicit unknowns and manual review remain central; tests use only synthetic content.
- Test/production coupling: no test fake ships in the runtime; existing offline demo and installed wheel remain genuine `kb` flows. Use synthetic metadata and check no credential or source leakage.
- Performance/license boundaries: keep benchmark observation offline, require no extra runtime or framework, and avoid GUI, scraping, background workers or added services.

## Phase Completion Checklist

- Tasks 10–12 satisfy acceptance, local Linux commands pass and qualified results are labeled.
- Update only the matching task checkboxes in `index.md` after verification.
