# Evaluation protocol

Knot Base evaluates retrieval, compiler fidelity and optional candidates without a
network, model download or canonical write. The baseline is intentionally small,
synthetic and reproducible.

## Trust boundary

- The corpus is an admitted synthetic bundle under `tests/fixtures/evaluation/v1/`.
- `manifest.json` pins the raw hash of every listed file and separate public/judgment
  subset digests. The installed registry (`src/knot_base/eval_corpora.json`) pins the
  manifest hash used by `kb eval run`.
- Public inputs (`vault/`, `sources/`, query text) are projected to workers. Judgments,
  answer atoms and provenance labels stay in the scorer projection.
- XDG application roots must not overlap the bundle. The loader rejects traversal,
  symlinks, hard links, executable/compressed inputs and unsafe roots. Unlisted bundle
  files are ignored and are never projected to a worker.
- The bundle is revalidated after execution and before publication; a changed manifest,
  public projection or judgment projection aborts the run.

## Corpus

- `smoke`: 10 notes, 14 queries.
- `medium`: 32 notes, 64 queries with long-source, multi-hop and unsupported tags.
- Notes carry UUIDv4 frontmatter, RU/EN text, tables, Mermaid, formulas, code, callouts,
  footnotes and PNG embeds. Sources and compiler cases are listed in the manifest.
- `JUDGMENTS.md` records the reviewed digests; `RIGHTS.md` records the self-authored
  provenance and redistribution basis.

## Metrics

- **Recall@k**: covered evidence groups in the top `k` ranked notes divided by all groups.
- **Precision@k**: credited unique groups divided by `k`; missing slots count as misses.
- **MRR@10**: reciprocal rank of the first credited note.
- **nDCG@5/10**: graded evidence (`2^grade-1 / log2(rank+1)`) against the ideal order.
- **Span coverage**: answer groups fully contained in the served context.
- **Span redundancy**: `1 - unique served bytes / total served bytes`.
- **Citation correctness**: a served group counts only when its note hash matches the
  judged source hash; exact text elsewhere earns no credit.
- **Answer correctness**: a deterministic extractive `answer_value`, when present, is
  compared with the judged atom. A wrong value on complete evidence is
  `incorrect_with_evidence`; a wrong value without support is `unsupported_answer`.
- **Multi-hop path recall/precision**: judged relation paths count as returned when any
  endpoint has served evidence and supported when every endpoint is served.
- **Outcomes**: `correct_grounded`, `correct_grounded_evidence`, `partial_evidence`,
  `incorrect_with_evidence`, `unsupported_answer`, `missing_evidence`,
  `correct_abstention`, `false_evidence`. A missing citation is a coverage miss; an
  abstention on an unanswerable question is a success, not a retrieval hit.
- **Operational cost**: first-query startup, five warm passes, nearest-rank warm p50/p95,
  index build time and bytes, peak process RSS, context tokens, and cost per correct
  grounded answer. Zero correct answers yield `null`, never `0`.

Truth is measured against origin bytes and exact hashes; the harness does not claim to
verify editorial meaning.

## Controlled arms

The native cohort runs the real v1-04 snapshot/FTS path with one declared change at a time:

- `native-lexical` vs `native-lexical-graph` (graph off/on, same feeds and budget)
- `native-l0` vs `native-l1` (structural expansion off/on, graph off for both)

Each arm builds an independent writable index under XDG cache with a matching logical
generation. Sharing one writable store is refused.

The HHKR A–F arms (fixed-size dense, structural dense, PageIndex-style tree selection,
hierarchical expansion, BM25 fusion, graph expansion) are listed as `NOT TESTED` because
no qualified offline dense model, tokenizer or tree adapter is admitted. No placeholder
score is emitted for them.

Suites are distinct:

- `baseline` — native lexical/lexical+graph, L0/L1, compiler identity control and the
  bundle-isolation safety preflight.
- `hhkr` — the baseline cohort plus the explicit A–F `NOT TESTED` rows; no unqualified
  model is executed.
- `compiler` — compiler identity control and safety preflight only; retrieval arms are
  absent. Real staged compiler observations and disposable review/apply gates are
  qualified by the test suite, not by the read-only CLI.

`--profile` accepts only `native-baseline` in this build; any other profile is refused
with `UNAVAILABLE`.

## CLI

```bash
kb eval run --corpus kb-eval-v1 --bundle "$PWD/tests/fixtures/evaluation/v1" \
  --subset smoke --suite baseline --json
kb eval run --corpus kb-eval-v1 --bundle "$PWD/tests/fixtures/evaluation/v1" \
  --subset smoke --suite compiler --json
kb eval report RUN_ID --format markdown
kb eval report RUN_ID --format json
kb eval compare BASE_RUN_ID CANDIDATE_RUN_ID --format json
```

Runs publish atomically under `$XDG_DATA_HOME/knot-base/eval/runs/<run-id>/`. The
manifest is the commit point; incomplete directories are ignored. A completed run is
never overwritten. Each run stores a source-text-free `traces` projection and the
judgment projection beside the receipt; their hashes are bound in the receipt and are
required for a successful read.

## Receipt

A receipt contains the schema version, opaque run ID, corpus revision and public/label/
manifest digests, build identity (package digest, version, source/installed kind, dirty
state), settings digest (profile, tokenizer, seed, budget, metric version), hardware,
network mode, per-arm status/scores/cost and the report/traces/judgments checksums.
Times, run IDs and hardware measurements are operational metadata; logical quality output
is stable for identical inputs. `compare` refuses corpus, revision, subset, suite, digest,
settings and network mismatches; hardware/build differences are surfaced as
`cost_mismatches` instead of blocking a quality comparison.

## Safety qualification

`kb eval run` records a bundle-isolation safety preflight. The real review/apply gates
are qualified only in `tests/integration/test_eval_safety.py`: approval without a TTY,
mismatched digest, attachment drift and explicit rejection all leave the vault digest
unchanged. Interrupted MOVE/ARCHIVE restoration and the EDIT crash matrix are recorded as
`NOT TESTED` in that harness; the existing v1-06 subprocess suite covers EDIT separately.
This document does not widen that claim. Compiler results from the CLI are an identity
retention control; the real staged compiler observation is exercised by
`tests/integration/test_eval_compiler_stage.py`.

## Reproducibility

```bash
bash ci/check-v1-07.sh
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check src tests tools
.venv/bin/python -m ruff format --check src tests tools
.venv/bin/python -m mypy
```

The script hashes the admitted bundle before and after the run and refuses accidental
edits. `ci/check-linux.sh` also runs the installed smoke, verifies the reported package
digest against the installed bytes and writes `eval-evidence.json` joining the source
SHA, wheel hash, package digest and corpus manifest when `KB_SOURCE_SHA` is supplied.
No credentials, model weights or network access are required.
