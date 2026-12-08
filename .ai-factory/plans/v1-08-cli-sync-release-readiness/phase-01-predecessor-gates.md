# Phase 1: Predecessor gates

Plan: [index.md](index.md)  
Tasks: 1–3  
Depends on: none; Tasks 1–3 are read-only until their prerequisites are met.

## Objective

Bind the design to the actual v1-01–07 deliverables and establish which claims can be tested, which block implementation, and which block release.

## Current-Code Evidence

| Path | Symbols / evidence | Why it matters |
|---|---|---|
| `docs/v1-01-existing-plan-and-implementation-retrofit.md` | Verified Contracts, Gate Results | Conditional historical evidence; old milestone numbering and SQLite status are superseded. |
| `src/knot_base/domain/{identity,structure,indexes,retrieval,context}.py`, `ports.py` | `NoteId`, `StructuralNodeId`, `DocumentTree`, `IndexFingerprint`, `AdaptiveRetrievalPolicy`, `ContextBudget`, index Protocols | Foundation contracts exist; phase ownership remains downstream. |
| `tests/architecture/{test_write_boundary,test_retrieval_boundaries,test_port_typing}.py` | Provider isolation, optional defaults, disjoint identities | Boundary gates must stay green. |
| `ci/check-main.sh`, `ci/check-linux.sh`, `tools/check_dependencies.py` | Main archive, offline installed gate, artifact/installed admission | Source checks and installed release qualification are distinct. |

## Files to Change

| Path | Action | Responsibility |
|---|---|---|
| `docs/release-readiness.md` | Create after preflight clearance | Maintain revision-bound evidence and separate required/optional claims; populate via Phase 5. |
| Existing implementation and predecessor plans | Read only | Preserve prior responsibilities and record blockers for their owners. |

## Task 1: Reconcile and pin the baseline

### Intent
Establish a reproducible baseline before changing behavior.

### Implementation Steps
1. Record `git symbolic-ref --short HEAD`, `git rev-parse HEAD`, and `git status --porcelain=v1`; require `main`. If the worktree contains edits, do not reset, commit, stash or silently include them. Obtain a reviewed clean baseline on `main`; any source-archive diagnostics are separately identified.
2. Read the retrofit's Verified Contracts against actual symbols above and run the targeted checks below. Use current ROADMAP for numbering, ADR 0009 for what code currently runs, and recorded owner-approved policy for what may ship.
3. Record each verified contract and provenance in the eventual release evidence table. Missing retrofit or incompatible foundation boundary stops subsequent tasks; route to v1-01 owner.

### Required Interfaces and Contracts
Evidence tuple: `revision`, `dirty`, interpreter/platform, gate ID, command, exit status, outcome and reason. `PASS` requires successful execution and assertions; `FAIL` means observed failure; `UNKNOWN` means unrun, skipped required assertion, or unqualified provenance. A historical result does not clear a new SHA.

### Requirement Evidence
Original Request Preflight and Dependencies; current ROADMAP; retrofit Verified Contracts. Clean `main` can be pinned; dirty or mismatched revision yields a blocked baseline with no mutation.

### Error Handling and Logging
`INFO` gate started/completed; `WARN` dirty/unsupported; `ERROR` contract mismatch. Retain exit codes, counts and redacted codes only; redact roots and raw Git stderr from shareable evidence.

### Tests
Run `git status --porcelain=v1` and `.venv/bin/python -m pytest -q tests/architecture tests/unit/test_safe_read.py`; use a private scratch `--basetemp` if needed.

### Acceptance Criteria
Contract evidence matches code and tests; local diagnostics label the dirty checkout if present.

### Verification
`git symbolic-ref --short HEAD` returns `main`; targeted pytest is green on the accepted revision.

## Task 2: Verify numbered predecessor handoffs

### Intent
Prove previous capabilities before composing them.

### Implementation Steps
1. Read the exact seven indexes listed in the manifest and their linked handoffs. Cross-check completed tasks against command help and test results rather than interpreting checked boxes as I/O evidence.
2. On the reviewed revision, run the complete suite and each numbered script, including all rich-block, reproducible citation, interrupted-operation and approval/recovery assertions. Inspect the v1-07 installed eval smoke and `eval-evidence.json` producer described in `.ai-factory/patches/2026-12-08-13.09.md` and record whether the selected revision includes them. Uncommitted code is interface evidence only. Capture command exit and skips. Mark a missing/incomplete predecessor, safety regression or losslessness failure an implementation blocker; return it to its owning milestone without redesigning it here.
3. Keep PDF/DOCX, unqualified model runtimes, external candidates and unrun L2/L3 arms separated from required model-free behavior.

### Required Interfaces and Contracts
Seven independently identified predecessor rows; v1-01 local gate plus v1-02–07 offline scripts. Required passing evidence includes stale proposal refusal and exact original retention. Optional results are never promoted by aggregate status.

### Requirement Evidence
Original Request Dependencies and HHKR Ownership; ROADMAP v1-01–07; predecessor indexes. A runnable offline baseline can proceed only when all required rows pass.

### Error Handling and Logging
`INFO` milestone/code/count; `ERROR` first required failure plus owning milestone; `WARN` optional not tested. No fixture bytes or private vault data.

### Tests
`.venv/bin/python -m pytest -q`; `for n in 02 03 04 05 06 07; do bash "ci/check-v1-$n.sh" || exit; done`; `.venv/bin/python -m ruff check src tests tools`; `.venv/bin/python -m ruff format --check src tests tools`; `.venv/bin/python -m mypy`.

### Acceptance Criteria
All required earlier gates are bound to one revision; blockers and optional omissions are explicitly distinguished.

### Verification
Run the above in empty per-run XDG dirs where prescribed. Expected: no failing requirements, with optional/installed-only skips individually attributed.

## Task 3: Qualify the policy inputs

### Intent
Prevent scope creep and unsupported license claims.

### Implementation Steps
1. Record official SQLite/FTS5 as public domain, currently admitted by ADR 0009. Original Request explicitly says OSI-approved runtime components, so obtain owner confirmation that this narrow exception applies to v1-08 before implementation is cleared; otherwise stop design-only and return the native-index dependency to the policy owner. Never add an alternative backend implicitly.
2. For the release path obtain reviewed first-party licensing/redistribution disposition, including the unresolved `CC0-1.0` question, and exact approved runtime/tool provenance for CPython, bundled SQLite, Git and invoked Linux tooling. Provision pinned wheelhouses separately via existing operator workflow.
3. Separate `release blocked` from source-test status. Until evidence is supplied, document `UNKNOWN` for unrun wheel/namespace/distro gates; `FAIL` for a verified policy mismatch left unresolved.

### Required Interfaces and Contracts
Each component record contains exact version, artifact hash or reviewed distro artifact ID, upstream SPDX/concluded terms, transitive and bundled runtime closure, maintenance/security evidence and obligations. No exception by analogy.

### Requirement Evidence
Original Request Linux/Open-source and Required 3/7/10; `.ai-factory/RULES.md`; ADR 0009; `docs/dependencies.md`. FTS5 absence is explicit `UNAVAILABLE`; policy failure cannot become a successful lexical smoke.

### Error Handling and Logging
`WARN` qualification input absent with gate ID; `ERROR` unapproved terms or digest failure. Never log repository credentials, environment values or full machine-specific paths.

### Tests
As operator, `.venv/bin/python tools/check_dependencies.py --phase artifacts --platform linux-x86_64-cpython312 --wheelhouse "$KB_WHEELHOUSE"`; use existing checker tests for missing hash/metadata; test FTS5 with `.venv/bin/kb doctor --json`.

### Acceptance Criteria
Policy decision is explicit before implementation; all required release inputs are auditable and every missing input still blocks release.

### Verification
Artifact check succeeds only on reviewed closure; `doctor` shows the actual FTS5 capability, never a license conclusion.

## Phase Risks and Mitigations
- Historical evidence can be mistaken for current proof: pin revision, environment and exact commands. Scope is baseline and policy only; no source change, migration or external fetch.
- Keep preparation bounded to one full source pass per revision, deterministic tests and aggregate redacted events. No dependency additions. Demo: run `kb doctor --json` under fresh XDG and show which evidence is local-only.

## Phase Completion Checklist
- Required local gates and explicit policy decision clear before Phase 2; unavailable release inputs remain blocking in the matrix.
- Update the manifest only after observed acceptance.
