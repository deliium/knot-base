# Phase 3: Structural context and bounded adaptive retrieval

Plan: [index.md](index.md)
Tasks: 5–6
Depends on: Phase 2 / Tasks 3, 4

## Objective

Return relevant original snippets and a minimal explanation of their place in the note or graph under a strict rendered-context budget.

## Current-Code Evidence

| Path | Symbols | Why it matters |
|---|---|---|
| `src/knot_base/domain/context.py` | `ContextRequest`, `ContextBundle`, `TokenCounter`, `deduplicate_segments` | Budget inputs are positive, the reserve is separate, the default counts codepoints, and the existing deduplicator can prefer an encompassing span by start offset. |
| `src/knot_base/domain/retrieval.py` | `AdaptiveRetrievalPolicy`, `RetrievalCapabilities` | Only adjacent upward escalation is accepted; L2 requires LLM capability and L3 also requires a semantic index. |
| `src/knot_base/domain/structure.py` | `DocumentTree`, `SourceSpan` | Structural hierarchy and note-byte coordinates are independent of cross-note adjacency and original blob coordinates. |
| `tests/unit/test_context_contracts.py`, `tests/unit/test_retrieval_contracts.py` | foundation tests | Preserve existing constructors/defaults and run these alongside new behavior tests. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/application/context_builder.py`, `tests/unit/test_context_builder.py`, `tests/property/test_context_selection.py` | Create | Select, render and account for bounded source-backed context. |
| `src/knot_base/application/retrieval_queries.py`, `src/knot_base/bootstrap.py` | Modify (query module introduced in Task 3) | Orchestrate L0/L1, keep deeper contracts unavailable, bind tokenizer/reader at composition. |
| `tests/integration/test_retrieval_context.py`, `docs/retrieval.md` | Create / extend | Prove deep nested context and document accounting and limits. |

## Task 5: Build strictly budgeted cited context

### Intent

Provide a reusable implementation for future compilation without granting editor, model or canonical-write authority.

### Implementation Steps

1. Implement `ContextBuilder.build_checked(request: ContextRequest, view: RetrievalSnapshot) -> Result[ContextSelection]`. `ContextSelection` contains the existing `ContextBundle`, rendered text, and a tuple of selection records `(segment ordinal, reason, verified citation)`; `build(request) -> Result[ContextBundle]` implements the existing port over the same immutable view. Reject revision mismatch before selection. Retain ranked focal content first; order optional candidates by verified-original evidence, heading breadcrumb lines, explicit adjacent/child matches, then bounded graph evidence. Ancestor breadcrumbs are heading line slices or presentation labels; never use a full enclosing section as context. Default to at most 3 ancestors, 2 relevant sibling/child lines or blocks combined per hit, and the first 10 ranked hits; optional expansion must match the query or be explicitly linked evidence. Never duplicate heading labels in the rendered payload when already selected as a slice.
2. Respect the coordinate domain during deduplication: note `(NoteId, note hash, byte interval)`; original `(source content hash, native locator/byte interval)`. Prefer verified original over weaker representations of the same evidence when both can fit; do not compare a blob byte offset to a note byte offset. Render verified text excerpts from a note slice (or explicitly mapped UTF-8 text source range) only. Evidence with a hash-verified non-text/page locator stays a citation, never an invented quote. A `ContextSegment.span` remains a note-owned span; the sidecar citation marks original coordinates and only verified note-to-original mappings can associate the two. Keep focal leaf over an overlapping ancestor; subtract already-selected intervals from plain text only at verified UTF-8/line boundaries, otherwise skip. Dedup repeated originals across notes. Never split a table, fenced block, formula, embed or other opaque block.
3. Render deterministic plain text (`\n\n` separators plus bounded, fixed section labels where applicable), count the **entire prospective rendered buffer** for every admission because tokenizer counts are not additive. Accept only if `tokens <= available_tokens`, bytes and characters within maxima. Measure graph selections under their own quarter-budget from Task 4 using the same counter, then verify them against the complete render. For a qualified model use its matching tokenizer and reserve template overhead; default to `utf8-byte-estimate-v1` without a model. Reject counters returning a noninteger, boolean or negative result. Keep `CodepointTokenCounter` for existing callers. Handle zero before constructing `ContextBudget`. If one plain-text candidate is too large, try complete in-bounds lines; skip opaque blocks. For a truncated original, recompute the original byte locator and digest and retain the unchanged note anchor for navigation; do not assign the original byte offsets to `ContextSegment.span`.

### Required Interfaces and Contracts

`ContextSelection` and its sidecar are read-only; `NO_EVIDENCE` and `BUDGET_EXHAUSTED` differ from `STALE_REVISION`. Budget is checked on actual render, including separators; `used_*` equals that measurement, and no-context returns empty render/segments and zero usage. Cap selection work at 80 proposals and 256 KiB rendered text even if configured budgets are higher. Token counter failures return `UNAVAILABLE` for model-specific assembly; no unverified substitution into that model’s context.

### Requirement Evidence

Original Request → HHKR #3–5 and Additional acceptance checks; v1-01 retrofit → context port and scope; `RULES.md` → evidentiary preservation. Exercise matrix C3/C4/C7/C9 in the index.

### Error Handling and Logging

Stale reads fail closed; unsupported locators stay references; exhausted budget is an explicit context abstention and does not erase valid ranked results. DEBUG `context_selected` reports used tokens/segments and elapsed time; WARN typed capability failure only. No query, paths, excerpts, source identifiers, or exception messages in stderr.

### Tests

`tests/unit/test_context_builder.py`: empty/zero/tiny, reserve/separators, tokenizer with nonadditive counts, invalid tokenizer results, repeated nested spans and source hashes, fresh original vs generated summary, UTF-8/CRLF multibyte boundaries, oversized intact table/fence and page locator. `tests/property/test_context_selection.py`: deterministic shuffled optional input, in-bounds slices, total budget and non-overlap, including varied Unicode.

### Acceptance Criteria

Deep-heading query retains the matching original slice and necessary heading lines without duplicating text or including the full document; bytes/lines can be independently verified. Valid search hits can coexist with empty context.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_context_contracts.py tests/unit/test_context_builder.py tests/property/test_context_selection.py` — contract and budget tests pass offline.

## Task 6: Orchestrate L0 and L1 without automatic model calls

### Intent

Keep direct retrieval, structural assembly, and optional later reasoning distinct for CLI and compiler clients.

### Implementation Steps

1. Implement `RetrievalQueries.search(request, options) -> Result[SearchResponse]` on the Task 3 snapshot. L0 returns ranked refs and no expanded context. L1 runs the same bounded candidate acquisition plus requested approved-graph expansion then Task 5. Keep candidates in `RetrievalResult`; attach optional `ContextSelection` and requested/effective mode diagnostics in the response.
2. Use `AdaptiveRetrievalPolicy.supports` against actual production capabilities to select an effective level no higher than either the request or the ceiling. A downgraded L1 request must be visible as L0 with `LEVEL_UNAVAILABLE`; L2/L3 requests fall back likewise, even with vectors. Keep `escalate`'s adjacent-only contract for future higher-level clients; do not simulate upward steps when downgrading. L0 ignores explicit graph expansion with `GRAPH_LEVEL_UNAVAILABLE` and never constructs graph context. No calls, iterations or cost are allowed for deeper reasoning; keep PageIndex as design only.
3. Bind the same read-only snapshot/counter to retrieval and context in `bootstrap.py`; do not reuse review/apply bundles. An empty set after grounding results in `RetrievalResult.abstained=True` and `NO_EVIDENCE`; never synthesize an answer.

### Required Interfaces and Contracts

`SearchResponse` contains `requested_level`, `effective_level`, `RetrievalResult`, optional context and safe diagnostics. No presence of a vector, source prompt or policy record can create a callable higher-level provider. Per-request hard caps apply before dispatch.

### Requirement Evidence

Original Request → HHKR #2–4, #7 and no mandatory generative model; `docs/adr/0006-hierarchical-retrieval-contracts.md` → adaptive levels. Matrix C1/C3/C4/C7/C10.

### Error Handling and Logging

DEBUG `retrieval_level_selected` and INFO `retrieval_completed` with allowlisted level/count/time; optional capability degrades with reason; invalid settings fail before indexing. Emit no model content or input.

### Tests

`tests/integration/test_retrieval_context.py`: real rich fixture and synthetic deep subheading, C1 vs C3 comparison, reserve/zero case, L2/L3 bounded fallback, empty evidence, poisoned instruction in note remains inert, stale read during rendering rejected. Assert zero generative calls and no review/apply capabilities.

### Acceptance Criteria

L0/L1 work in the network-disabled fixture run, with explicit evidence and effective level. Unsupported deeper requests never trigger execution.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_retrieval_contracts.py tests/integration/test_retrieval_context.py tests/architecture/test_retrieval_boundaries.py` — existing and new constraints pass.

## Phase Risks and Mitigations

- A parent span can drown out the matching leaf: render ancestor header lines only; prefer focal evidence and prove exact non-overlap.
- A token estimate can undercount another model: use matching reviewed tokenizer for actual model delivery; report estimate identity for offline use.
- Context is data: no dependencies or new subprocess/network adapters admitted here; no file access from text. Relevance gating, fixed caps, TDD on all budget and scope failures.

## Phase Completion Checklist

- Tasks 5–6 meet acceptance criteria and their Linux commands pass.
- Update progress only in `index.md` after verification.
