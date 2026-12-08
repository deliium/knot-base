# Phase 2: Retrieval study and measurements

Plan: [index.md](index.md)  
Tasks: 3–4  
Depends on: Phase 1 / Tasks 1–2.

## Objective

Run a model-free lexical/graph control and a separately identified six-arm HHKR study, with auditable comparisons at ranked and served-evidence boundaries.

## Current-Code Evidence

| Path | Symbols / artifacts | Reuse |
|---|---|---|
| `src/knot_base/application/retrieval_queries.py`, `retrieval_graph.py`, `context_builder.py` | `RetrievalQueries.search`, `SearchOptions`, `SearchResponse`, `BudgetedContextBuilder` | Real native query policy with feed filters, confirmed graph bounds and grounded context; L0 does not imply body-only BM25. |
| `src/knot_base/application/retrieval_snapshot.py`, `src/knot_base/adapters/retrieval_fts.py`, `vector_store.py`, `local_embeddings.py` | `build_retrieval_snapshot`, FTS5 generation binding and optional dense storage/provider contracts | Do not assume configured real model, dense-only ranker, focal-only assembly or C adapter. |
| `src/knot_base/application/retrieval_metrics.py`, `tools/benchmark_retrieval.py`, `tests/fixtures/retrieval-judgments.json` | Existing note-level scores and 13 development judgments | Reuse pure helpers where definitions agree; smoke benchmark stays backward compatible. Its process RSS and note relevance do not qualify the new study. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/application/eval_retrieval.py`, `src/knot_base/adapters/eval_retrieval.py` | Create | Study registry, controlled arm policies, native query projection and optional dense/tree seams. |
| `src/knot_base/application/eval_metrics.py`, `src/knot_base/domain/evaluation.py` | Create / extend | Closed trace schema and pure evidence/answer metrics. |
| `tests/integration/test_eval_retrieval.py`, `tests/unit/test_eval_metrics.py`, `tests/property/test_eval_metric_properties.py` | Create | Pair controls, hand-computed metrics and invariants. |

## Task 3: Implement the arm controls

### Intent

Measure effects of structure, lexical fusion and graph separately under frozen settings.

### Implementation Steps

1. Run `native-lexical` and `native-lexical-graph` at L1 with identical `("identity", "lexical", "surface", "suffix")` feeds, dense off, only graph toggled. Name them native lexical-feed controls (tree-derived units and heading fields remain). Capture input candidates versus served graph contributions: existing graph append/reorder can reorder a saturated top-k while serving zero graph hits. Reuse production ranking unchanged. Allow a minimal positional trace projection of actual graph paths/results when necessary; keep missing paths explicitly unavailable instead of inferring from feed names. Run a separate native L0/L1 pair with structural feed and graph off for both, context and expansion behavior reported separately.
2. Freeze these A–F profiles. Use existing span/tree, FTS, embedding and graph ports; add only experiment orchestration. Give A/B/C focal-only budgeted context. D/E/F share one-hop parent/child assembly (at most one parent and two children per focal anchor, no siblings in the primary study); E/F share BM25 fusion; F adds confirmed graph expansion with depth ≤2, ≤5 distinct seed UUIDs, ≤32 visited nodes, same byte/token caps and no canonical relation candidates. Order focal originals before expansion; relation targets without verifiable anchors count as discovery only.

| Arm | Exact intervention | Eligibility |
|---|---|---|
| A | Fixed-size dense windows: 128 Unicode code points, stride 96, mapped back to whole UTF-8 boundaries; never cite a partial rich block as intact. | Qualified local embedding model and comparable tokenizer/budget. |
| B | Dense structural leaf/short-note units, rich blocks atomic, no expansion. | Same model/weights/pooling and input caps as A. |
| C | PageIndex-style vectorless selection over hierarchy with original spans; budget all tree-selection calls. | Qualified usable offline adapter; only its compatible query cohort may enter paired analysis; PDF parsing is separate. |
| D | B plus bounded parent/child expansion, no rank alteration from expansion. | Same dense representation/rank as B. |
| E | D plus FTS5 BM25 fusion over the same structural units; deterministic reciprocal ranks `1/(60+rank)`, ties by UUID/span. | Exact BM25 feed, no identity/suffix/surface bonuses. |
| F | E plus bounded graph candidates appended in stable `(depth, relation ID chain, UUID, byte start)` order, selecting at most two slots in served context by filling from remaining budget; report graph-limited and saturated contexts explicitly. | Same E ranking/assembly, graph-only delta; keep this experimental policy distinct from production native reorder. |

3. Store ranked evidence before expansion, served spans (including expansion and graph sources), and path metadata after assembly. For A–F spend at most 75% of the usable context tokens on focal and structural evidence; F may additionally use the remaining share for at most two verified graph slots, with identical total caps and unused shares reported. Include a separate exploratory comparison against E spending the spare share on focal evidence before making a practical adoption claim. For L2 long-source ablation, compare identical L1 initial inputs and frozen local model/generator with and without extra bounded calls; use only eligible questions and separate measured overhead. L3 is deferred, never implicit. No placeholder embedding scores or dense-unavailable lexical fallback under A/B/D/E/F. Unsupported local/model/adapter configuration: explicit `NOT TESTED` with reason and no score; started-but-failed arms retain failure diagnostics and are not eligible for paired claims.

### Required Interfaces and Contracts

- `ArmSpec` (arm ID, algorithm and versions, corpus, seed, model, tokenizer, feed, graph, budget and network config) and `RetrievalTraceV1` (query ID, normalized rank slots, projected evidence locators, served spans and byte/token totals, candidate/served path IDs, typed abstention/result state, call counters). Validate span bounds and corpus hashes as phase 1. Start `k=1,5,10`, cap candidate feeds at 40 each, serve max 10 focal hits and cap context at 1,024 tokens including prompt reservation (256), ≤8 KiB and ≤4,096 code points; if a model limit is tighter, freeze a smaller common cap before scoring. Native uses the named conservative project counter and records its units; local-model pairs use an exact audited tokenizer plus provider accounting with no estimate labelled actual. Reject too-large atomic inputs for B–F and report count; never silently truncate them for dense parity.
- Each trial builds independently in a private store keyed by run/arm/trial; share only read-only model and corpus bytes. Store identity and logical generation are different: `retrieval_snapshot._generation` hashes the content/versions/revision, so matched native controls should share the same logical generation on an identical projected snapshot, but must have distinct writable roots, build receipts and caches. Assert the expected generation against the index on every query; a different generation fails the same-snapshot native comparison rather than proving isolation. Record arm seed/thread settings and separately time parse/structure, graph construction, embeddings and FTS/index work.

### Requirement Evidence

- Original Request §§ HHKR 1–5 and additional checks; v1-04 owns production retrieval. Compare B→D, E→F, L0→L1; native lexical control remains runnable without A–F. C cannot be renamed native L1.

### Error Handling and Logging

- Stale/mismatched generation, malformed trace or changed settings invalidates trial; no fallback or cross-arm cache use. `DEBUG eval.arm.start/end` with arm ID, index fingerprint, seed, safe counts and timing; `WARN` with fixed reason only.

### Tests

- `tests/integration/test_eval_retrieval.py`: run the native pair on actual `knowledge-vault`, assert one config difference, equal snapshot digest and logical generation, separate index roots, and two actual builds. Simulate mismatched generation and a cross-arm store reuse attempt; neither may emit paired scores. Include help/no help/distractor cases, graph rank saturation, no result, strict budget, oversized atomic block, and graph noise; test an injected fake model only to verify configs/dispatch and separate roots with no scored candidate publication. Assert unsupported C and disabled L2 states. Keep existing retrieval suites green.

### Acceptance Criteria

- Native lexical and lexical+graph use independently built stores with matching logical generation and input digest. Every A–F row is either actually measured or visibly `NOT TESTED` with a reason; pairings are attributable to declared interventions.

### Verification

- `.venv/bin/python -m pytest -q tests/integration/test_eval_retrieval.py tests/integration/test_retrieval_graph.py tests/integration/test_retrieval_context.py`; `bash ci/check-v1-04.sh`.

## Task 4: Score evidence and operational cost

### Intent

Separate retrieving a relevant note, serving supporting evidence, answering correctly, and paying for the result.

### Implementation Steps

1. In `eval_metrics.py`, compute note-level ranking on unique UUIDs keeping first occurrence and deterministic ties, and span ranking separately on unique exact locators. A ranked span earns credit only when it contains a full required annotated evidence span of matching UUID/source/version/hash; repeated hits for one group cannot earn more credit. Give overlapping slots redundancy credit only in the redundancy metric. For ranked positive cases compute `Recall@k = covered groups / all groups`; `Precision@k = credited slots/k` (missing slots count as misses); MRR@10 is inverse first credited rank or zero; nDCG@k uses `2^grade−1`/`log2(rank+1)` and the corresponding ideal grade ordering. Note-level relevance collapses evidence groups to unique UUIDs, max grade per note. Where one result matches multiple groups, prioritize grade then stable ID for ranking credit; coverage scores all groups independently. Report zero-relevance slices separately with false-evidence and grounded abstention rates, never inflate rank scores by counting them as successes. Report eligible and missing denominators for every metric.
2. For served context compute strict group coverage (any full alternative in union of valid served intervals) and span redundancy `1−unique bytes/total evidence bytes`, grouped by source+hash. Citation correctness verifies UUID, source hash, time/version and byte support for the answer atom; merely exact text elsewhere or citation to synthetic summaries is insufficient. Path precision compares full ordered typed directed chains against allowed alternatives; separately report multi-hop success requiring a full valid path and necessary served anchors. Missing citation/path is a coverage miss; precision is null when none returned. Unsupported answers require explicit grounded abstention; distinguish `missing_evidence`, `incorrect_with_evidence`, `unsupported_answer`, `correct_grounded`, and expected abstention. On a preregistered extractive cohort, use a deterministic answer mode: query text uses a documented question template with a named field and version qualifier; extract the only matching labelled scalar from served original lines, with that line's citation; abstain on none or nonidentical values. No gold, query-ID lookup, or per-case logic in the extractor. Native search otherwise emits evidence; answer accuracy/cost per grounded answer is null unless evaluated by the extractive mode, a frozen local structured-answer profile, or a separately identified blinded human rubric. Use the same one across paired arms, and report noneligible cases.
3. Time the first pass in a fresh worker and five warm passes in the same worker, with a fixed seeded query order shared by the arms. Label the first pass process-cold (OS cache is uncontrolled; only the first query has a cold process). Report first-query startup separately from warm query percentiles. Compare the ordered logical traces across passes, omitting only timing/resource/run IDs; a missing or invalid query counts as a failed attempt, not a deterministic success. Aggregate quality per unique query, not per repeat. Use monotonic wall time with nearest-rank p50/p95 and counts, per-arm process tree RSS peak with declared measurement method (mark unmeasurable GPU/runtime fields null), baseline versus peak disk and final index bytes. Record one-time work, search, context and inference separately; instrument actual attempted/sent calls, input/output tokens and human edit time/count. `cost_per_correct_grounded_answer = query cost per evaluated pass / correct grounded positive answers in that pass`, including failed calls; timing repeats stay separate or use both numerator and denominator from the same repeated workload. Report optional amortized indexing at declared volume. Report CPU seconds, tokens and RSS/disk even with no currency rates; rates and units must be explicit. Zero correct → null with denominator; count correct abstentions separately.

### Required Interfaces and Contracts

- Pure metrics consume `JudgmentV1` and completed traces only. Output `{value|null,numerator,denominator,status}` plus cohort/tag/split, invalid count and repeat stats. Pair on identical query IDs with eligible outcomes; errors are reported (and cannot disappear from coverage), metrics pre-registered per deployment. CI equality excludes measured telemetry and run metadata only.

### Requirement Evidence

- Original Request §§ HHKR 2, 4–5 and Required 3, 6. Rank scores describe discovery; evidence/answer and costs gate adoption; no single Recall@k winner.

### Error Handling and Logging

- Reject unknown kinds, duplicate query rows, changed provenance or NaN; null where undefined, never silently zero. `DEBUG eval.score.complete` counts by metric/cohort; `WARN` on noncomparable traces without identifiers that expose source text.

### Tests

- `tests/unit/test_eval_metrics.py`: hand-score ties, stale version, duplicate spans, partial coverage, missing evidence vs wrong answer vs valid abstention, missing context, zero relevant and zero answers. `tests/property/test_eval_metric_properties.py`: coverage/ranks bounded, no duplicate credit, monotonic coverage as supported spans are added, same inputs produce same scores.

### Acceptance Criteria

- Per-arm quality and runtime costs can be recomputed from safe stored evidence and versioned metrics, without source text logs or model calls.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_eval_metrics.py tests/property/test_eval_metric_properties.py tests/unit/test_retrieval_metrics.py`.

## Phase Risks and Mitigations

- Confounded comparisons: freeze a configuration manifest and refuse mismatched pairs; separate native and six-arm outcomes. Model/root leak: use Phase 1 isolation, no new mandatory package, and Phase 4 exact model/runtime license qualification. Memory/graph blowups: bounded work, per-arm measurement and fail rather than substitute.

## Phase Completion Checklist

- Verify Tasks 3–4, reproducible held-out configuration and evidence status for each arm before updating the ledger.
