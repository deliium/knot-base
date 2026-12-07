# Phase 4: Optional local dense retrieval and external adapter seams

Plan: [index.md](index.md)
Tasks: 7–8
Depends on: Phases 1–3 / Tasks 1, 3, 6 for Task 7; Task 3 for Task 8

## Objective

Compare raw-leaf and heading-aware local dense retrieval without changing the vectorless default; document bounded comparison seams for QMD and PageIndex.

## Current-Code Evidence

| Path | Symbols / section | Why it matters |
|---|---|---|
| `src/knot_base/ports.py` | `EmbeddingProvider`, provider metadata | Existing typed capability; extend by composition instead of adding a second generic embed API. |
| `src/knot_base/domain/indexes.py`, `src/knot_base/domain/records.py`, `src/knot_base/ports.py` | `IndexFingerprint`, `EmbeddingModelInfo`, `SemanticIndex` | Existing compatibility and semantic view contracts; model input metadata must refine these rather than replace them. |
| `docs/dependencies.md` | Candidate comparison template | Optional and external components still require qualification and offline evidence. |
| `src/knot_base/runtime/settings.py`, `src/knot_base/runtime/paths.py` | settings loading and XDG isolation | Optional configuration and artifact roots enter only at the CLI/composition edge. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `docs/retrieval-adapter-qualification.md` | Create | Record exact model, weights, tokenizer, runtime, candidate licenses and benchmark decisions with distinct statuses. |
| `src/knot_base/adapters/local_embeddings.py`, `src/knot_base/adapters/vector_store.py` | Create after admission for concrete runtime | CPU-only explicit local inference and bounded hash-keyed reusable derived vectors. |
| `src/knot_base/application/retrieval_queries.py`, `src/knot_base/bootstrap.py`, `src/knot_base/ports.py` | Modify | Compose optional provider, rank dense results, and define candidate-only QMD comparison port. |
| `tools/check_dependencies.py`, `requirements/platforms.json`, `requirements/locks/`, `requirements/licensing/` | Modify only on admission | Use a separate platform/profile key and exact lock/ledger files, preserving the baseline closure. Add verification for runtime and model assets outside distribution metadata. |
| `tests/unit/test_vector_store.py`, `tests/unit/test_local_embeddings.py`, `tests/integration/test_dense_retrieval.py`, `tests/unit/test_retrieval_candidate_hints.py`, `tests/architecture/test_retrieval_boundaries.py` | Create / extend | Validate metadata, fallback, fake-provider behavior, genuine offline qualification and capability boundaries. |

## Task 7: Qualify and implement optional local dense retrieval

### Intent

Provide an opt-in CPU route for RU/EN discovery and measure it independently of baseline availability.

### Implementation Steps

1. Land the typed dense capability and fake/absent-provider fallback regardless of artifact availability. Track concrete inference qualification separately in the implementation record; it must not hold the vectorless CLI or baseline benchmark. First candidate: `intfloat/multilingual-e5-small`, dimension 384, attention-mask mean pooling, L2 normalization, `query:` / `passage:` prefixes. Evaluate a pinned ONNX export, ONNX Runtime CPU, and a pinned local tokenizer. Inspect exact licenses, maintenance, conversion, redistributability, native closure and hashes. Run dependency artifact and installed checks plus SBOM for the selected profile. The existing gate checks installed Python distributions and wheel ELF links; additionally verify the interpreter/native runtime and model/tokenizer bundle by exact digest and include that evidence in the profile inventory. If artifacts cannot be admitted, record `NOT TESTED`; full real-embedding acceptance stays pending.
2. Add trusted operator provisioning under isolated `XDG_DATA_HOME/knot-base/models/<approved-profile>/` with an allowlisted model manifest and guarded local reads. Use CPU only, no remote code/tokenizer plugins or dynamic custom operators; verified self-contained model (no external data references), no pickle. Inference accepts capped byte strings only, no paths/URI, environment credentials or approval inputs. For approved native inference, run a fixed isolated helper with no vault handle, constrained local inputs, no network in qualification, max two compute threads, batch 16 and 512 model tokens; enforce a bounded timeout and kill/reap a timed-out worker. Proposed initial qualification caps: 1 GiB RSS, 500 MiB installed model assets, 5 s query timeout; record actual CPU/RSS/disk and profile restrictions. Ship no weights by default; operator may obtain exact artifacts in a separate consented maintenance action.
3. Partition variants `raw-leaf-v1` and `heading-leaf-v1` (heading path joined by LF and leaf payload) and select one per build or search; default to heading-aware only when dense is explicitly requested. Embed eligible leaf blocks only; mark any representation truncated at a model-token boundary and retain the citation span. No eager document/section/summary vectors. Key float32 vectors by leaf source bytes digest, exact model input hash, parser/segmentation versions, variant, model/runtime/weights/tokenizer/options hashes, dimension, pooling and normalization. Validate size, norm, finiteness and checksum. Atomically publish a complete manifest keyed by `(generation_id, approved_profile_digest, variant)` that maps active UUID/node/span references to the reusable vector keys. Publish only after all vector objects exist and the baseline generation still matches; an unfinished build must leave baseline search available and may leave unreachable objects, never a partial active manifest. Reads select exactly one manifest without modifying anything; wrong variant, stale manifest or an incomplete/corrupt object set takes the entire request through fallback. Verify a same-note edit with an unchanged leaf can reuse that leaf's vector.
4. When explicitly requested, compute one bounded query vector; score active vectors by exact cosine dot product up to 25,000 vectors, keep 100 candidates with stable ties, and hydrate only through Task 3’s current snapshot. If corpus exceeds cap, timed out, weights/index missing, malformed or unsupported, emit `SEMANTIC_UNAVAILABLE` plus bounded reason and use normal vectorless retrieval; never present a partially loaded generation as complete. Dense-only hits are suggestions, not evidence of an asserted fact; without lexical matches or qualifying verified evidence, expose only through a separately marked exploratory list (no citations passed as support, `NO_EVIDENCE` for the evidence result). Default is disabled; even with installed weights do not import/probe/start inference unless opted in.

### Required Interfaces and Contracts

Implement `LocalEmbeddingProvider` using `EmbeddingRequest`, `Vector` and `EmbeddingModelInfo`; compose the per-note semantic `IndexFingerprint` with the finer cache metadata. Stored vector header carries engine, model revision, tokenizer, artifact hashes, dimension, pooling, limits, normalization, variant and input provenance. `RetrievalQueries` receives a bounded semantic candidate list keyed by the same UUID+span identity as lexical; existing candidates retain `path="semantic"` or `"hybrid"` and full per-method provenance in the sidecar. No dependencies move into domain/application.

### Requirement Evidence

Original Request → HHKR #2, #6, #8, required scope #5–6; `docs/dependencies.md` → preinstall/installed evidence. Matrix C1/C5/C6.

### Error Handling and Logging

INFO one `semantic_fallback` per explicitly requested operation with allowlisted reason; DEBUG count and elapsed time, no query, input bytes, model path, raw vector or subprocess stderr. Partial batches cannot be published. Provider failure never hides stale core data.

### Tests

`tests/unit/test_vector_store.py` covers parser/chunking/model/options/tokenizer changes, stale generation, wrong variant, corrupt/missing objects, norm and dimension. `tests/unit/test_local_embeddings.py` covers explicit enablement, caps, prefixes, manifests, timeouts and nonfinite values. `tests/integration/test_dense_retrieval.py` covers opt-out and absent-model fallback, interruption after partial vector writes, a baseline advance before manifest publication, unchanged-leaf reuse, and separately qualified real CPU weights in a network namespace.

### Acceptance Criteria

Default search remains independent of optional binaries; local dense works when admitted and installed, with reproducible versioned output and complete traces. Missing artifacts produce normal vectorless results and a reason; fake success is never reported as real embeddings qualification.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_vector_store.py tests/unit/test_local_embeddings.py tests/integration/test_dense_retrieval.py` — core/fake cases pass. After admission, `unshare --user --map-root-user --net -- bash ci/check-v1-04.sh --local-model` uses an operator-provisioned approved profile; report real CPU case `NOT TESTED` if unavailable. Run dependency `--phase artifacts` and `--phase installed --sbom` for the selected profile.

## Task 8: Define candidate-only QMD comparison seam

### Intent

Make external ranking experiments replaceable without changing canonical storage or granting external tools write authority.

### Implementation Steps

1. Add `QmdCandidateProvider` Protocol in `ports.py`: `rank(request: RetrievalRequest, export: RetrievalExport) -> Result[tuple[ExternalCandidateHint, ...]]`. `RetrievalExport` is a bounded, explicitly prepared synthetic/consented data projection with generation binding, opaque handles and plain text; no real vault path. Hint = handle, one-based rank, optional finite score. Enforce 100 hints, generation binding and uniqueness; ground only mapped handles against Task 3, ignore unknowns, never accept paths or snippets from adapter as citations. Keep actual adapter out of default composition and production CLI.
2. Write a documented spike in `docs/retrieval-adapter-qualification.md`: test synthetic export against pinned candidate, measure ranking/latency/RSS/index disk, map ranks back, document process isolation, output grammar, network/model downloads and compatibility. PageIndex is a separate future source-level branch-selection experiment at L2 over bounded tree views, not the canonical all-vault hierarchy. Do not execute unavailable or unqualified candidates. No reusable code or format import if licenses/closure not admitted.

### Required Interfaces and Contracts

Candidate hints cannot mutate graph, read locator-selected paths, send private data by default or decide trust/approval. A missing candidate backend reports `NOT TESTED` with exact missing evidence in the spike.

### Requirement Evidence

Original Request → HHKR #7/#10 and required scope #7; `docs/dependencies.md` → qualification template. Matrix C8.

### Error Handling and Logging

DEBUG counts of accepted/rejected hints, INFO experiment status; no payloads, paths, or third-party errors. Failing adapters have no effect on CLI baseline.

### Tests

Create `tests/unit/test_retrieval_candidate_hints.py` for fake hints (unknown/stale handles, duplicate ranks, nonfinite scores, cap); extend `tests/architecture/test_retrieval_boundaries.py` for no default adapter, vault writer, process or network capability. No dependency on Task 7's tests.

### Acceptance Criteria

Seam and documented spike exist; default runtime never contacts QMD or PageIndex. Any reported pass identifies actual qualified artifacts and test execution.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_retrieval_candidate_hints.py tests/architecture/test_retrieval_boundaries.py` — candidate isolation passes without either tool.

## Phase Risks and Mitigations

- Weight terms, binary closure and upstream project license may differ: gate exact artifacts individually.
- Dense scoring can exaggerate weak matches: keep exploratory hits distinct and publish measured benchmark results only.
- Do not transfer source text, ambient privileges or runtime filesystem access to optional code; no adapter controls vault writes.

## Phase Completion Checklist

- Verification commands pass; qualification status, caps and measured footprint are documented.
- Update progress only in `index.md`; record outstanding real-runtime acceptance separately when qualification is blocked.
