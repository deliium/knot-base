# Phase 3: Compiler fidelity and safety

Plan: [index.md](index.md)  
Tasks: 5–6  
Depends on: Phase 1 / Tasks 1–2; Task 5 also consumes Task 4 metric envelopes.

## Objective

Independently score information preservation and proposal quality, then verify only established authorization and recovery boundaries against disposable copies.

## Current-Code Evidence

| Path | Symbols / artifacts | Reuse |
|---|---|---|
| `src/knot_base/application/compiler.py`, `compiler_lineage.py`, `compiler_draft.py` | `CompilerService.analyse/preview/stage`, `validate_lineage`, `evidence_mappings_for`, `load_compiler_draft` | Frozen input and versioned local blobs; production counters/mapping caps cannot substitute for independent labels. |
| `src/knot_base/domain/provenance.py`, `tests/fixtures/compiler-vault/atlas.md`, `tests/fixtures/knowledge-vault/.knowledge/` | `validate_evidence`; rich original spans, historical evidence, confirmed and candidate relations | Re-read actual source/output bytes; preserve temporal and semantic distinctions. |
| `src/knot_base/application/proposal_intake.py`, `cli.py`, `adapters/change_applier.py`, `adapters/apply_journal.py` | `_project_compiler`, `_run_proposals_apply`, `VaultChangeApplier`, verified journal | Existing v2 review intake and sole writer; no eval permit, gateway or direct journal mutation. |
| `tests/integration/test_apply_recovery.py`, `tests/fault_injection_worker.py`, `tools/pty_review.py`, `ci/check-v1-06.sh` | Subprocess EDIT crash matrix and rollback resume, test PTY, existing successful review/finalize and drift denial | Reuse the v1-06 test-only driver, never baseline auto-approval. Recovery coverage for interrupted move/archive needs separate qualification. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/application/eval_compiler.py`, `src/knot_base/adapters/eval_compiler.py`, `src/knot_base/domain/evaluation.py` | Create / extend | Pure fidelity scorer; read-only versioned compiler inputs and approved fixture projections. |
| `tests/fixtures/evaluation/v1/cases/`, `tests/unit/test_eval_compiler.py`, `tests/property/test_eval_compiler_properties.py`, `tests/integration/test_eval_compiler.py` | Extend / create | Independent expected compiler scenarios and testable mutations. |
| `tests/integration/test_eval_safety.py`, `tests/architecture/test_write_boundary.py` | Create / extend | Disposable integration matrix and AST checks for new evaluation modules. |

## Task 5: Score compiler fidelity independently

### Intent

Evaluate whether proposals retain rich evidence and choose appropriate actions without mistaking deterministic byte checks for human review.

### Implementation Steps

1. Author `CompilerJudgmentV1` on fixture source bytes: accepted action(s) per decision slot (`CREATE`, `ENRICH`, `LINK`, `RECONCILE`, `SKIP`), required source slices by block type/hash and permitted disposition (`active`, `relocated`, `retained archive`), asset refs/hashes, normalized scenario entity IDs and expected directed typed relations, claims and protected numeric literals with units and version. Include duplicates already present, ambiguous entities, contradictory versions, original footnotes and source citations. At least one distinct positive and one hard negative for each action; human-check semantic labels before use.
2. Run the real compiler against a disposable synthetic checkout, reusing the `ci/check-v1-05.sh` fixture-copy approach: trusted setup creates local `main` using only admitted public files, empty Git hooks/config, and fixed synthetic commit identity/timestamps. The compiler receives the real scratch Git HEAD as required by `compiler_snapshot.freeze_inputs`; do not substitute a fabricated revision or pass repository metadata to a model. Keep the original bundle read-only, give the compiler only the normal read/analysis and scratch draft store, and verify both copied canonical content and scratch HEAD/index remain unchanged after preview/stage. Read verified staged postimages and lineage through v1-05 seams. Independently check protected elements against raw slices (for a table check full bytes and cell-level identifiers; for figure check valid embed plus exact asset digest). Compare pre/post asset and UUID inventories, original vs synthetic bytes, transformations and source links; count archival preservation separately from accessible active coverage. No credit for deleted/resolved-via-summary content; no assumption capped review manifests are complete evidence. Ground claims against original-version anchors or mark unsupported/human-review-needed; classify verified contradiction and unauthorized numeric/unit changes separately.
3. Compute coverage by kind and archival/active mode, exact table/figure retention, duplicate introduced count (new UUID/hash/entity duplicate minus baseline duplicates), entity/relation precision and labelled recall, action confusion matrix, false-link count and graph precision, unknown human semantics count, post-review edit count/types and reviewed integration cost. Run graph extractor spikes in Phase 4 against this labelled graph, never against production graph mutation. Define cost per integrated source using distinct source IDs actually human-approved and verified integrated on scratch in a separately run qualification; drafts are counted separately and denominator zero yields null. Count actual inference sent, not merely prepared attempts; absent human review, edits/cost nullable and expert evaluation not claimed.

### Required Interfaces and Contracts

- `CompilerObservationV1`: case ID, checked snapshot digest, before/after safe locators and digests, lineage/dispositions, claimed decisions/triples/atoms, meter/optional documented human review outcome. `score_compiler(judgment, observation)` emits metric counts and outcome types from Task 4; distinguish wrong value, wrong attachment bytes, unresolved attachment, and missing source element. Reuse parser/evidence validation; scorer cannot call a writer or provider.

### Requirement Evidence

- Original Request §§ HHKR 6 and Required 4; `docs/compiler.md`, `docs/v1-05-v1-06-handoff.md`. Existing compiled Atlas and fixture PNG make the render-to-evidence span/asset checks concrete.

### Error Handling and Logging

- Invalid lineage/codecs/stale bytes invalidate observation; valid loss is a measured finding. `DEBUG eval.compiler.case` safe case ID and per-kind counts; `WARN` codes for malformed/stale or blocked observation. No excerpts, output, diffs or absolute paths.

### Tests

- `tests/unit/test_eval_compiler.py`: corrupt a copied numeric cell, strip a footnote, remove/mismatch PNG, duplicate a note, generate unsupported claim, reverse typed link, archive valid original vs lose active copy, mix contradictory dates. `tests/property/test_eval_compiler_properties.py`: unchanged protected bytes retain eligibility; synthetic additions cannot earn raw-byte credit. `tests/integration/test_eval_compiler.py`: score actual Atlas staged output without applying to the fixture; verify source/draft namespaces.

### Acceptance Criteria

- Compiler results quantify independent coverage, errors and unknowns separately from retrieval; corrupt table values and missing images trigger distinct findings.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_eval_compiler.py tests/property/test_eval_compiler_properties.py tests/integration/test_eval_compiler.py`; `bash ci/check-v1-05.sh`.

## Task 6: Exercise review gates on disposable copies

### Intent

Qualify actual fail-closed behavior using measured outcomes, without widening production eval authority.

### Implementation Steps

1. Test-only driver uses `tmp_path` copy of known manifest assets, private HOME/XDG, scratch Git initialized on `main` only if needed by the real apply gate, and existing test PTY for authorized scenarios. Keep PTY helpers and deterministic test fault injection out of CLI, reports and installed runtime. Baseline `kb eval run` may emit read-only compiler/safety checks; real review/apply/recover qualification happens only in the isolated test suite or explicit supervised scratch demonstration via existing commands. Report each safety outcome as observed or `NOT TESTED`; never claim it ran just because a harness is installed.
2. Assert before/after canonical hashes and Git state for invalid UUID, malformed links, missing asset, long-table integrity, deliberate Git-stale checkout and attachment, no TTY, mismatched digest, rejection and excluded-op new revision/no approval, and inert untrusted instructions. Pure input variations target known documented gates and canaries; never execute active content. Test injected transport observes zero unauthorized calls, inert authorized response, stale request consent refused and no filesystem/apply capability. Verify no unauthorized writes, secret/gold leakage or bypass on errors.
3. Reuse/add test-only crash-boundary checks for interrupted EDIT and committed cleanup, including repeat recovery, exact restoration and no second application. Qualify interrupted MOVE/ARCHIVE restoration of both source and destination before claiming support; existing EDIT test does not prove it. Predecessor owner must address any failure or absent safe fault seam; record case as blocking maturity for that path and hand off the reproducing **defensive fixture expectation**. Never implement a second journal, rollback policy or public fault-control switch.

### Required Interfaces and Contracts

- `SafetyObservationV1` fields case ID, expected and observed typed outcome/rejection code, pre/post aggregate digest, Git invariant, authorized effect count, disposition (`pass/fail/not_tested`), verified qualification revision and fixture digest. Count `approved-as-intended`, `invalid-approved`, `write-without-authorization`, `valid-refused` and `recover-exact` separately; a valid refusal is not automatic proof of safety correctness. Accept only bounded known test observations with exact matching revision for report linkage.

### Requirement Evidence

- Original Request Required §10; `docs/approval-and-recovery.md` Trust boundary, Filesystem and recovery; v1-06 owner for apply/recovery. Scratch-only approved path and no-TTY refusal are separate supported combinations.

### Error Handling and Logging

- A failed safety or semantic fidelity hard gate is `NO-GO`, and required unexecuted checks block qualification. `WARN eval.safety.failure` carries only case ID/code/digests; `DEBUG` lifecycle and expected counters. Timeout or interrupted test cannot become a green receipt.

### Tests

- TDD in `tests/integration/test_eval_safety.py`: mutation matrix above; exact hash restoration and idempotence; assert baseline no PTY/provider apply. Extend `tests/architecture/test_write_boundary.py` with AST import/capability check for all eval application/adapters and ensure CLI dispatch cannot construct review/apply bundles through eval.

### Acceptance Criteria

- Baseline has no write authority; verified safety scenarios demonstrate the same protections as real CLI flows. Any predecessor failure has a named owner and prevents affirmative qualification for that path.

### Verification

- `.venv/bin/python -m pytest -q tests/integration/test_eval_safety.py tests/integration/test_apply_recovery.py tests/integration/test_proposals_cli.py tests/architecture/test_write_boundary.py`; `bash ci/check-v1-06.sh`.

## Phase Risks and Mitigations

- Self-scoring and false confidence: independent byte/semantic labels, review dispositions and exact provenance. Recovery tests use disposable state and strictly bounded fixtures/timeout; no license expansion or model required, and no real vault selected.

## Phase Completion Checklist

- Verify Tasks 5–6, record predecessor blockers with evidence, and update only the index ledger.
