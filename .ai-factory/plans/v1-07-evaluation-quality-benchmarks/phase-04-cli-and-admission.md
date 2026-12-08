# Phase 4: CLI, evidence reports and candidate admission

Plan: [index.md](index.md)  
Tasks: 7–8  
Depends on: Phases 1–3 / Tasks 1–6.

## Objective

Ship an offline `kb eval` entry point with traceable results and an evidence-based policy for deciding whether future strategies warrant adoption.

## Current-Code Evidence

| Path | Symbols / artifacts | Reuse |
|---|---|---|
| `src/knot_base/cli.py`, `bootstrap.py`, `adapters/derived_store.py` | `main`, `compose_read_analysis`, `compose_data_store` and derived-store guard/publish conventions | Use normal argparse edges and XDG, new isolated evaluation composition only. |
| `docs/retrieval-adapter-qualification.md`, `docs/source-adapter-qualification.md`, `docs/dependencies.md`, `tools/check_dependencies.py` | Existing defer records and reviewed platform license gate | Exact artifact/version, maintenance and offline qualification before executing candidates. |
| `ci/check-linux.sh`, `tests/integration/test_installed_cli.py`, `pyproject.toml` | Offline wheel/install entry, no runtime dependencies | Verify `kb eval` from a wheel without bundling mutable state or requiring host services. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/cli.py`, `src/knot_base/bootstrap.py` | Modify | Add `eval run/report/compare` and analysis-only evaluation composition. |
| `src/knot_base/application/evaluation.py`, `src/knot_base/domain/eval_receipt.py`, `src/knot_base/adapters/eval_store.py` | Create | Run orchestration, strict receipt, atomic publisher and verified readers. |
| `src/knot_base/eval_corpora.json`, `pyproject.toml` | Create / modify | Package static allowlist of synthetic corpus IDs and exact manifest digests; corpora stay in Git fixture bundles and are supplied separately to installed CLI. |
| `src/knot_base/adapters/eval_candidate.py` | Create if a candidate qualifies | Narrow, optional runner with platform sandbox and validated projections; otherwise only registry records in docs/profile config. |
| `tests/integration/test_eval_cli.py`, `tests/unit/test_eval_receipt.py`, `tests/integration/test_installed_cli.py`, `ci/check-v1-07.sh`, `ci/check-linux.sh` | Create / modify | Verify deterministic offline commands, installed entry, unavailable statuses and publication recovery. |
| `ci/check-main.sh` | Modify | Pass the exact archived `main` SHA to qualified CI for the external source-to-wheel evidence record. |
| `docs/evaluation.md`, `docs/evaluation-candidate-qualification.md`, `README.md` | Create / modify | Protocol, design rationale, decision rules, measured comparisons or explicit unavailable evidence. Route through `/aif-docs`. |

## Task 7: Publish reproducible evaluation receipts

### Intent

Make the result reproducible, comparable and inspectable without running retrieval or inference again.

### Implementation Steps

1. Add `kb eval run --corpus kb-eval-v1 --bundle ABSOLUTE_FIXTURE_DIRECTORY [--subset smoke|medium] [--suite baseline|hhkr|compiler] [--json]`; default smoke/baseline. Baseline runs native pair, L0/L1, compiler scoring and read-only safety controls; report A–F as `NOT TESTED` for this profile. `hhkr` runs same control plus requested preregistered A–F/L2 profiles with qualified offline local settings (optional controlled `--profile PROFILE_ID`); `compiler` runs compiler and read-only controls with retrieval arm fields unavailable. No `--vault`, ambient data/provider discovery or default API. Exact manifest digest must match packaged admission; copy verified bundle bytes only. `kb eval report RUN_ID [--format json|markdown]`; `kb eval compare BASE_RUN_ID CANDIDATE_RUN_ID [--format json|markdown]`; default Markdown for both. Use strict opaque IDs and closed formats, fail unknown versions, no reevaluation. Report typed user errors using CLI conventions (0 for valid report or completed experiment incl. optional skips, existing argument error for malformed args, nonzero failure for required-run, validation or comparison-gate failures; report/report files remain readable when a valid experiment concludes `NO-GO`).
2. Publish under private XDG data `knot-base/eval/runs/<run-id>` using a dedicated generated ID, sibling staging and existing guarded atomic/fsync patterns; per-run lock and exclusive publication; manifest with JSON/Markdown/trace content hashes is the commit point. Never overwrite completed data. A crash may leave a private partial directory, ignored by readers; next run creates a fresh ID, no automatic deletion of unknown files. Arm scratch/index lives outside report tree in XDG cache. Do not write report into vault or cwd. Verify dataset unchanged after run. Read report and compare from validated complete JSON/trace plus hashes; use same projection for Markdown, JSON and file artifacts. Prevent log/report injection via closed fields and escaping; no secrets, raw prompts or source bytes.
3. `RunReceiptV1`: schema and metrics versions, `BuildIdentityV1`, corpus ID/exact input/label hashes, frozen case IDs and settings digests, complete profile and executed commands (relative or placeholder paths + selector IDs), seed/repeat policy, SQLite/FTS/parser/index versions and generations, model ID/version/weight hash/pooling/dimensions/runtime, tokenizer/measurement units, OS/kernel/CPU/GPU/RAM/threads, elapsed index/query/inference breakdown, network mode, result/evidence status and checksums. Times, opaque run IDs and hardware measurements need not be identical; deterministic logical projection excludes only operational metadata. Produce a Markdown arm/candidate table with status, exact configuration, command, corpus revision and scores or reason. Claim comparable paired deltas only after checking corpus/label/metric/tokenizer/model/seed/budget/profile/hardware compatibility (hardware mismatch limits cost comparison, code revision may vary for declared regression tests). Incompatible comparisons report named mismatches and no deltas, except explicitly allowed differing intervention fields.
4. Resolve `BuildIdentityV1` from the running package, never from the current directory or fixture checkout. For a source checkout, bind real Git HEAD and a canonical relative-path digest of the imported package sources and package data; carry dirty status explicitly. For a wheel install, use the distribution metadata and verify actual installed package bytes against recorded hashes, following `ci/check-linux.sh`'s installed-file verification. Hash sorted package-relative `(path, SHA-256)` pairs; report distribution version and the resulting package digest without inventing a Git SHA or claiming the digest is the wheel hash. Installed replay can compare two valid identical package digests; cross-build qualification requires a verified source-to-artifact mapping. Missing or invalid evidence permits inspection of results but blocks claims that depend on it. A random working-directory Git checkout or an environment string cannot confer build identity.

### Required Interfaces and Contracts

- `EvaluationRun`, `RunReceiptV1`, `compare_receipts`; run IDs are lowercase UUIDv4 in a separate namespace, any formatted code/trace hashed before publish. Fixed suites, no uncontrolled `--output`, network or approval handles. Named optional profiles resolve from a preregistered registry: schema version, allowed arm IDs, exact admitted local model/adapter and artifact digest, approved tokenizer, arm budgets and pinned experiment seed. No arbitrary command fields or user-created profile names can enable an adapter. Typed statuses: `EVALUATED`, `DEFERRED`, `LICENSE-BLOCKED`, `NOT TESTED`; matrix arms missing data always display `NOT TESTED`, with an underlying candidate status and reason. Failed executed experiments carry `ERROR` reason, no usable score. Required upstream failures do not create a complete success receipt.

### Requirement Evidence

- Original Request HHKR 4–5, additional checks and Required 2, 6, 8; CLI seam, XDG and use of shipped canonical identity are governed by project architecture. Valid offline run/report/compare and corrupt/incompatible/read-only operations each have tests.

### Error Handling and Logging

- Interrupted publication, incompatible schema, absent snapshot/HW needed for a claim or unsafe source returns a fixed error; never silently pick a different corpus. `DEBUG eval.run.*` and `eval.report.*` with opaque IDs/revisions and counts; `WARN` for incomplete/corrupt/comparison mismatch.

### Tests

- `tests/unit/test_eval_receipt.py`: strict decode, digest binding, comparison compatibility/version checks, safe Markdown. `tests/integration/test_eval_cli.py`: temporary XDG, offline repeat logical equality, immutable fixture, both report formats, per-arm outputs, simulated writer crash/concurrent runs, corrupt receipt, malformed ID and empty optional profiles; no socket and no apply/approval capability. Extend the installed test with an admitted bundle and a smoke run from outside the source tree; run from an unrelated Git checkout and assert it does not supply the build revision, then simulate a recorded-file hash mismatch and assert comparison refuses it.

### Acceptance Criteria

- Fully offline installed `kb eval run`, `report` and `compare` emit reproducible logical results and traceable JSON/Markdown; unsupported packages require no install; partially written reports are never observed as completed.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_eval_receipt.py tests/integration/test_eval_cli.py tests/integration/test_installed_cli.py`; `bash ci/check-v1-07.sh`.

## Task 8: Gate candidate experiments and adoption

### Intent

Base recommendations on evidence and independently reviewed dependencies; never turn an experiment into a required v1 runtime.

### Implementation Steps

1. In `docs/evaluation-candidate-qualification.md` record for each exact candidate: assessed scope/source URL, release/tag and date, hashes, declared and concluded SPDX/OSI evidence for code, full native/transitive/tooling closure, weights/tokenizer and terms including redistribution/data processing, compatible obligations and maintenance/Python/Linux support. Document offline/no-download setup, judged interface overlap, timeout/CPU/GPU/RSS/disk limitations and failure modes. Before executing audited binaries/models, gate exact artifacts, isolated read-only projections with no home/repo/gold access, bounded subprocess with no shell, network namespace or equivalent verified deny mode, and schema-validate bounded stdout. Default is deferred; stop on missing licensing evidence. Record `LICENSE-BLOCKED` only on an established failed admission, not a guessed license. If adoption is later requested, require separately reviewed lock, ledger, SBOM and operator qualification.
2. Select comparison in order: local embedding runtime before QMD (native exact lexical and native+same local embeddings references), PageIndex tree adapter on long-source cohort, one of Graphify/Cognee/LightRAG in that order if a qualified extractor exists (independent false-link/typed precision, no promotion), Docling and/or MarkItDown where matching import formats are applicable (retention/citation comparison against current supported import; unsupported PDF/DOCX native cells stay `NOT TESTED`). Candidate inventory also includes OpenKB, Graphiti, HippoRAG, RAPTOR-like clustering and local rerankers/document embeddings; keep remaining candidates explicitly deferred. Optional RAGAS secondary metrics and Langfuse export are deferred/off by default, with no imports in the baseline. Local CPU before GPU trials where feasible; report separately by hardware. Defer live HTTP by default; if an operator qualifies a separate run use existing `compose_llm` stdlib HTTP boundary and per-request digest approval, synthetic allowlist only, exact endpoint/model, explicit max 1 call/query (L2 local budget may be 2), 32 calls per remote qualification run, 256 output tokens/call, fixed dollar cap preauthorized from declared rates, deadline, no retries or redirects; no key, personal content or labels in receipts. No HTTP needed for baseline/tests.
3. Freeze thresholds below on development results **before** reading held-out outputs, version any revisions and retest with a fresh held-out seal if thresholds or settings change. Compute paired 95% percentile bootstrap on topic families (10,000 seeded draws), report paired total, independent family count and per-slice attrition, base/candidate/delta and interval for B→D, E→F, L0→L1 and eligible L2; label fewer than 30 eligible paired questions or fewer than 10 families exploratory, insufficient for adoption. CI enforces deterministic regression/fidelity checks; latency and RSS gates drive operator recommendations on matched hardware, not flaky CI stopwatch assertions.

| Decision | Preregistered proposed rule |
|---|---|
| Safety and rich fidelity | Zero unauthorized/cross-root writes, data leakage, unsupported claims approved, invalid links promoted, protected numeric changes or exact table/figure loss on required fixtures. Any failure or unverified required safety gate blocks. |
| General non-regression | Held-out primary grounded rate (answer if evaluated; otherwise fully supported evidence coverage explicitly labelled) lower confidence bound of delta ≥ −2 percentage points; no increase in observed unsupported-answer or false-evidence rate; positive gains never justify fidelity regression. |
| Document-level embeddings | Enable only if paired primary point gain ≥5 pp with lower bound >0 and same-context/index cost measured; if substantial, run second held-out, CPU and optional GPU scaling and separately propose opt-in adoption. |
| Local reranking | Same candidate limit, point gain ≥5 pp with lower bound >0 in nDCG and primary non-regression; p95 query ≤1.25× native comparable reference. |
| Graph expansion | Multi-hop complete-support gain ≥5 pp with lower bound >0 and ≥95% labelled path precision; p95 ≤1.25× graph-off; false links or low path quality keep it disabled and route label/edge/depth audit to v1-03/v1-04. |
| L2 tree reasoning | Long-source correct grounded answer gain ≥5 pp with lower bound >0 against L1 using same answer model, ≤2 total local model calls/query, no budget/safety failures and no worse cost per correct grounded answer. |
| RAPTOR-like clustering | Consider only after long-source errors persist after L1 and optional L2; ≥5 pp confirmed grounded gain or ≥20% lower median context bytes with primary non-regression, original evidence only for citations. No clustering infrastructure before separate approval. |

   Optional strategies generally require ≥5 pp primary quality gain where applicable, ≤1.5× p95 query latency, ≤1.5× peak RSS and final disk of matching reference, within declared absolute machine budget. Report measured cost per supported/grounded outcome where defined; conflicting bounds or uncertainty give `DEFERRED`, never automatic enablement.
4. Add the bounded Linux demo described in the index. `ci/check-v1-07.sh` uses an explicit `KB_BIN` and `KB_PYTHON` override (defaults: the repository development venv) and a private temporary HOME/XDG. Qualified `ci/check-linux.sh` passes both binaries from the just-installed venv, uses the exact admitted fixture bundle and runs from outside the checkout; no `PYTHONPATH` or fallback executable. Inspect both receipts and fail on logical drift without requiring zero latency deltas. Check the reported package digest against an independent readback of the installed bytes. `ci/check-main.sh` passes the exact archive source SHA into this qualified runner; after verification, emit a machine-readable evidence record joining that SHA, the existing `wheel.sha256`, the verified package digest, and corpus manifest hash. Runs outside the archive flow omit the SHA unless independently tied to the build. Document how to retain this CI evidence with the run receipt and explain metrics, replay, blocked arm reasons and upstream handoffs. Publish only observed results.

### Required Interfaces and Contracts

- Candidate boundary is `probe/configure -> typed status` then `run(public_input, caps) -> validated observations`, no shell/source execution or vault writer; optional benchmark only. Decision output records ruleset hash and PASS/NO-GO/INSUFFICIENT EVIDENCE, with separate machine profile and candidate status. Artifacts are owner-approved before installation; no mandatory dependency changes.

### Requirement Evidence

- Original Request HHKR 7, additional checks, and Required §§5–7, 9–10; `docs/dependencies.md` Candidate comparison template; ADR 0006 § Decision 8. Verified local-only baseline, optional adapters, unavailable-case projection and explicit opt-in network modes are distinct.

### Error Handling and Logging

- Decline missing artifacts, isolation/hash/maintenance/closure or network authorization, reject over-budget results; `DEBUG eval.candidate.probe` and `WARN` safe status/reason, no untrusted stdout. A useful but inconclusive experiment remains deferred.

### Tests

- `tests/integration/test_eval_cli.py`: no candidate import/network in baseline; fake qualified/unavailable/blocked adapter statuses, pair sample-size and threshold checks, hash and capability failures. If optional runner lands, test timeout/projection/output isolation and artifact mismatch offline; no downloaded weights or paid call required in tests.

### Acceptance Criteria

- Every candidate and A–F row has reproducible evidence or an explicit status; paired uncertainty and upgrade criteria are visible; CI has no hosted dependency.

### Verification

- `bash ci/check-v1-07.sh`; `.venv/bin/python -m ruff check src tests tools`; `.venv/bin/python -m ruff format --check src tests tools`; `.venv/bin/python -m mypy`; qualified network-isolated `ci/check-linux.sh` only with the operator wheelhouse. See index rollout.

## Phase Risks and Mitigations

- Data exposure and dependence on external labs: default to locked synthetic bundles and read-only/offline runtime; qualify platform isolation and SPDX chain before execution. Hardware confounding: report machine, tokenizer, settings, uncertainty and prerequisites; compare only compatible measurements.

## Phase Completion Checklist

- Verify Tasks 7–8, docs checkpoint, offline and optional statuses, candidate thresholds and qualified-gate evidence before updating the index ledger.
