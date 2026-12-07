# Phase 5: CLI, offline benchmark and downstream handoff

Plan: [index.md](index.md)
Tasks: 9–10
Depends on: Phases 1–3 plus the Task 7 capability/fallback contract; real Task 7 qualification gates dense acceptance only. Task 8 is needed for the external-candidate spike record, not CLI execution.

## Objective

Ship inspectable offline CLI behavior, reproducible comparative measurements, and a tested retrieval input contract for the future knowledge compiler.

## Current-Code Evidence

| Path | Symbols / pattern | Why it matters |
|---|---|---|
| `src/knot_base/cli.py`, `src/knot_base/bootstrap.py` | argparse routing, `--json`, `_graph_for`, separate capabilities | Use existing CLI/result/graph behavior and keep optional features absent from default bootstrap. |
| `src/knot_base/diagnostics.py`, `src/knot_base/domain/results.py` | `DiagnosticSink`, allowlisted operations, `Result` | Emit only safe events and explicitly typed errors; keep stdout for the response. |
| `tests/conftest.py`, `tests/fixtures/{rich-vault,knowledge-vault}` | fixture copies, checked hashes | Exercise real rich RU/EN structure and approved evidence. |
| `ci/check-v1-02.sh`, `ci/check-v1-03.sh`, `ci/check-linux.sh` | offline demos, qualified installed command | Reuse CI conventions and distinguish smoke, local suite and qualification. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/cli.py`, `src/knot_base/bootstrap.py`, `src/knot_base/diagnostics.py` | Modify | Compose new CLI routes, schema, validation and safe telemetry without changing TOML settings. |
| `tests/integration/test_retrieval_cli.py`, `tests/fixtures/retrieval-judgments.json` | Create | Assert end-to-end contract and stable evidence relevance labels. |
| `tools/benchmark_retrieval.py`, `tests/unit/test_retrieval_metrics.py`, `ci/check-v1-04.sh` | Create | Compute comparative metrics and provide stable offline demo/trusted optional-model path. |
| `ci/check-linux.sh`, `tests/integration/test_installed_cli.py` | Extend only on backend admission | Keep the baseline no-SQLite assertion and verify the separate qualified interpreter/FTS5 profile. |
| `README.md`, `docs/retrieval.md`, `docs/architecture.md`, `docs/development.md`, `docs/threat-model.md`, `docs/retrieval-adapter-qualification.md` | Create / modify through docs checkpoint | Document commands, truthful evidence and limitations, XDG data, handoff and trust boundaries. |

## Task 9: Expose stable search, indexing and graph commands

### Intent

Put retrieval behind normal `kb` entry points with the same data and decisions available to typed API consumers.

### Implementation Steps

1. Add `kb index build --vault ABS [--rebuild] [--dense off|local] [--dense-variant raw-leaf-v1|heading-leaf-v1] [--json]`, `kb search QUERY --vault ABS [--level l0|l1|l2|l3] [--limit N] [--note UUID] [--path REL] [--source SOURCE_ID] [--heading TEXT] [--tag TEXT] [--origin UUID] [--graph] [--dense off|local] [--dense-variant raw-leaf-v1|heading-leaf-v1] [--context-tokens N] [--json]`, and `kb graph path --from ENDPOINT --to ENDPOINT --vault ABS [--max-hops N] [--kind TYPE ...] [--direction out|in|both] [--as-of UTC_INSTANT] [--json]`. Accept the owner's verified backend/runtime profile through composition, not user input. Keep new defaults at the CLI for this slice: L1, dense off, graph off, limit 10, context 1,024 estimated tokens / 16 KiB / 8,192 characters. An explicit dense variant requires `--dense local`; otherwise reject it before opening state. Preserve existing strict TOML validation rather than adding an unspecified settings precedence. Reuse `_parse_endpoint` and `TemporalContext`'s full UTC timestamp format (for example `2026-12-07T00:00:00Z`); do not advertise date-only arguments. `kb graph path` uses the current pinned v1-03 graph directly and works without a lexical index or model.
2. Serialize versioned JSON: `ok`, `schema_version`, `revision`, `generation`, requested/effective levels, coverage, ranked hit/citation arrays with span coordinates and mode contributions, context status/segments and budget measurements, and safe diagnostic codes. Build emits delta counts and active backend; path emits existing typed status, partial, bounded path and evidence IDs/statuses. Human output explains derivation, insufficiency and cutoff; escape controls in paths and snippets displayed on terminals. `NO_EVIDENCE` and valid `no_path` use zero exit with explicit status; stale/corrupt/missing index, unsafe scope, malformed invocation or required backend failures use established CLI error conventions. `--level l0` outputs no expanded context. CLI documents `--` before a query starting with a dash and never interprets source text as arguments.
3. Wire opt-in composition at each route. Search/path read only; build alone receives the guarded derived writer. Add allowlisted telemetry operations and numeric summary fields (elapsed, candidate counts, tokens, local embedding calls, generative calls), preserving existing `DiagnosticSink` behavior and stderr separation. Timing is not embedded in deterministic ranked payloads; benchmark records it separately. Inspect `--verbose` injection and redaction cases; omit raw query, excerpts and private identifiers from logs.

### Required Interfaces and Contracts

Same `SearchResponse` and graph result drive both output projections. `--json` never contains DEBUG logs; content is shown only on explicitly requested result stdout. Empty context at zero budget is separate from no evidence and stale results. Unknown flags/settings never turn on providers.

### Requirement Evidence

Original Request → HHKR #7/#9, required scope #9–10; repo RULES → XDG-only derived writes, redacted stderr, approval separation. Matrix C1–C10.

### Error Handling and Logging

Use structured DEBUG stage signals and INFO completion; redacted error codes for route/option/IO failures; plain-text controls cannot create extra logical terminal records. Return transient/corrupt errors consistently across human and machine projections.

### Tests

`tests/integration/test_retrieval_cli.py`: stable defaults, parity/exit mapping, graph before build, strict UTC instant and date-only rejection, correct dense variant/fallback, invalid variant without opt-in, L0 graph diagnostic, mixed generations, injection, terminal controls and log separation. Extend `tests/architecture/test_retrieval_boundaries.py` and `test_write_boundary.py` for the new files and to deny writer/gateway capability.

### Acceptance Criteria

Normal CLI discovers the expected spans and confirmed paths offline; no command grants canonical writes or uses an LLM. Foreign/invalid settings cannot change security policy.

### Verification

`.venv/bin/python -m pytest -q tests/integration/test_retrieval_cli.py tests/integration/test_installed_cli.py tests/architecture/test_retrieval_boundaries.py tests/architecture/test_write_boundary.py` — CLI and boundaries pass on Linux.

## Task 10: Benchmark and document offline acceptance

### Intent

Measure the hypothesis and make the reproducible demo and compiler handoff usable on small/medium Linux vaults.

### Implementation Steps

1. Pin data and judgments in `tests/fixtures/retrieval-judgments.json`: use copies of existing rich-vault and knowledge-vault separately (do not merge distinct vault IDs); add a temporary nested bilingual note with CRLF, table, fenced code, approved reference and no-match query. Judgment uses vault/UUID/hash/note span or typed source locator, not brittle display rank. Include exact ID, symbol, RU inflection, ambiguous alias, graph path, evidence absence and multilingual paraphrase cases; grade only matching verified identities/spans. Independently label expected supportive context separately from hit relevance so L1 is not rewarded merely for longer payloads.
2. Compare a lexical-only experimental feed, L1 lexical+structural, L1 with graph, and (if admitted) each dense variant. Invoke the shared retrieval API with an explicit benchmark-only feed selection; public L0 may use heading matches so `--level l0` alone is not proof of a lexical-only control. Assert active feeds in benchmark output. Freeze fixtures/config/backend versions and use top 10, Recall@1/5/10 and MRR@10, separate zero-relevance false-evidence rate, and separate exploratory-discovery metrics for dense-only suggestions. Report context coverage, duplicates, size, timings, RSS, storage and calls. Label a new process or freshly built index as such rather than claiming an OS-cold cache; use one warmup and five measured repetitions and report median/p95 and sample count. Publish only measured results; unavailable artifacts remain `NOT TESTED`.
3. `ci/check-v1-04.sh` creates a private scratch/XDG tree, hashes and copies fixtures, exercises the installed `kb`, and checks stable ranks, precise deep excerpts, heading-only context, no overlap, no evidence, a graph path before index build, refresh and absent-weight fallback. Add `--local-model` for an admitted operator profile. Keep `ci/check-linux.sh`'s no-SQLite default; only an owner-admitted separate profile may assert the required FTS5 runtime instead. Qualification must verify the exact interpreter and linked runtime and perform an FTS5 smoke, not merely turn off `KB_EXPECT_SQLITE_ABSENT`. Distinguish expected unavailable-profile checks in baseline CI from the explicitly requested backend/demo qualification (which fails on missing prerequisites).
4. Finish the mandatory `/aif-docs` checkpoint. Explain deployment limits, query syntax, CI, no-evidence vs unavailable status, offline model provisioning, telemetry/redaction and storage recovery. Record consumer contract for future compiler: same revision/generation, ranked sources, selected context and explicit insufficiency as data only; preview/review/apply and claims stay downstream. Add one fake consumer check that receives a cited result without constructing a ChangeSet or gaining approval capability.

### Required Interfaces and Contracts

Benchmark output distinguishes records/elapsed statistics from assertions; stable ordinal rankings and judgments are machine-readable. Demo exercises representative existing vault fixtures and a minimal synthetic addition; no committed model files or runtime state. Performance targets are initial bounds, not benchmark results.

### Requirement Evidence

Original Request → Additional acceptance checks, benchmark acceptance and scope #6/#9; `docs/development.md` → offline tooling and fixture rules. Matrix C1–C10.

### Error Handling and Logging

Report unavailable profiles and illegal fixture drift explicitly; do not write user vaults. Verification failures name a stable check ID and use synthetic materials; telemetry emitted by `kb` retains redaction. Fail performance verification on resource caps, never on unqualified latency claims.

### Tests

`tests/unit/test_retrieval_metrics.py`: ties, duplicate hits, empty/negative cases and not-tested strategies; `tests/integration/test_retrieval_cli.py`: offline smoke and fake consumer. On the admitted optional profile run real reproducibility and missing-model integration separately.

### Acceptance Criteria

Offline demo passes; evidence and span judgments reproduce. Report compares lexical-only and structural L1 on identical cases, plus graph and qualified dense variants when available, with no unsupported quantitative benefit claims.

### Verification

`bash ci/check-v1-04.sh`; `.venv/bin/python tools/benchmark_retrieval.py --strategies lexical,l1,l1-graph --json`; `.venv/bin/python -m pytest -q tests/unit/test_retrieval_metrics.py tests/integration/test_retrieval_cli.py`; `.venv/bin/ruff check src tests tools`; `.venv/bin/ruff format --check src tests tools`; `.venv/bin/python -m mypy --strict src/knot_base tests/fakes.py`. Run qualified installed checks through `ci/check-linux.sh` in a network namespace using the admitted profiles; absent operator artifacts remain explicitly unqualified.

## Phase Risks and Mitigations

- Small synthetic corpus cannot prove general improvement: include negative cases and publish limits/methodology.
- Add no benchmark or CLI dependency; only use previously admitted local components. Hard caps on graph, candidate, indexing and context apply in benchmarks too.
- Keep fixtures and binaries separate: only reviewed synthetic test data and fixtures belong in Git; cache and model artifacts stay under isolated XDG.

## Phase Completion Checklist

- CLI/demo/metrics/static gates pass on the appropriate profiles; release/optional evidence is honestly labeled.
- Docs checkpoint and consumer handoff are complete; update progress only in `index.md`.
