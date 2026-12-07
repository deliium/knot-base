# Phase 2: Deterministic direct search and approved graph expansion

Plan: [index.md](index.md)
Tasks: 3–4
Depends on: Phase 1 / Tasks 1, 2

## Objective

Provide multilingual, grounded L0 search and path explanations over the same immutable generation, with strict limits and no model calls.

## Current-Code Evidence

| Path | Symbols | Why it matters |
|---|---|---|
| `src/knot_base/ports.py` | `LexicalIndex`, `RetrievalStrategy`, `RetrievalProvider`, `TypedKnowledgeGraph` | Preserve existing protocols and result types. |
| `src/knot_base/domain/retrieval.py` | `RetrievalRequest`, `RetrievalCandidate`, `RetrievalResult` | Existing result requires note hash, node ID, span and explicit abstention. |
| `src/knot_base/application/knowledge_queries.py`, `src/knot_base/domain/provenance.py` | `resolve_entity`, `validate_evidence`, `render_excerpt` | Reuse resolution and verify evidence against actual bytes, not a display excerpt or an unvalidated record. |
| `src/knot_base/adapters/knowledge_graph.py`, `src/knot_base/cli.py` | `InMemoryKnowledgeGraph`, `_graph_for` | Current graph uses confirmed relations; `expand` drops cutoff information, while `path` reports it. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/retrieval_index.py`, `src/knot_base/domain/search_tokens.py` | Extend / create | Search options, typed citation sidecars, deterministic token normalization. |
| `src/knot_base/application/retrieval_queries.py`, `src/knot_base/adapters/retrieval_fts.py` | Create / extend | Exact and ranked candidate generation, hydration, fusion, and bounded literal MATCH. |
| `src/knot_base/adapters/knowledge_graph.py`, `src/knot_base/domain/knowledge_graph.py`, `src/knot_base/ports.py` | Modify | Add opt-in, bounded expansion page and degree-capped path without breaking existing callers. |
| `tests/unit/test_retrieval_queries.py`, `tests/unit/test_search_tokens.py`, `tests/property/test_search_tokens.py`, `tests/integration/test_retrieval_graph.py` | Create | Exercise bilingual evidence, fusion, lookup ambiguity, graph cutoffs and injections. |

## Task 3: Implement grounded lexical ranking and fusion

### Intent

Provide an inspectable structural/lexical baseline and a common contract for future candidate sources without adding a language service.

### Implementation Steps

1. Add `SearchOptions` with exact UUID/relative path/source ID filters, normalized tag/alias/title/heading filters, optional wikilink origin `NoteId`, opt-in graph and dense modes, and context limits (Tasks 4–7). Validate query ≤2 KiB UTF-8, ≤32 normalized terms and public limit 1–100; reject malformed types, blank/whitespace query and unsafe relative paths before loading any index. Route exact IDs/paths through exact columns and reuse `resolve_entity` ambiguity semantics; do not return an arbitrary alias or liken a lexical match to identity. Explicit UUID/path/tag filters are hard constraints across all channels, never RRF bonuses.
2. Use NFC + casefold for lexical terms, with `ё` folded to `е` in the search channel only. Extract letter/digit terms and identifier components, plus an exact surface-symbol channel for filenames, UUID and code such as `FooBar::read_value` and `C++`; ASCII-encode these exact terms from UTF-8 so SQLite punctuation does not change identity. Normalize query and index the same way. Use `unicode61` with `remove_diacritics 0` on normalized lexical columns, and a separate bounded low-rank Russian suffix channel: longest match from `ами`, `ями`, `ого`, `ему`, `ах`, `ях`, `ы`, `и`, only for wholly Cyrillic terms with at least four letters left. Emit stem aliases for all eligible words including the unchanged stem, keep exact tokens higher, measure fixture recall and collisions, and document this heuristic's misses (including irregular forms), no full morphology. Never normalize stored source bytes or coordinates.
3. Keep the seven weighted lexical columns in the primary FTS table. Use a second rowid-aligned FTS table with two columns (`surface`, `ru_stem`) for exact symbols and suffix aliases; restrict each auxiliary MATCH to its fixed column so a stem cannot score as a surface hit. Emit NFC/case-preserving UTF-8 hex tokens prefixed with `x` for the surface channel; preserve exact path/UUID matching with regular columns as well. Compile each feed as an OR of quoted terms, deduplicated before execution. Bind the MATCH expression and fixed-clause filters; do not execute MATCH for an empty feed. Reject NUL, encoding failures and inputs with no indexable terms or exact selector. Use BM25 weights `(8, 6, 4, 2, 5, 1, 3)` on the primary table, and a heading-column-restricted query for the structural feed. Use stable SQL ordering by score then unit identity before the 100-hit cap. Share one monotonic deadline across feeds (initial 1 s); interruption yields typed `UNAVAILABLE` with a bounded deadline diagnostic, not `BUSY` or exhaustive `NO_EVIDENCE`.
4. Hydrate each unit in the current generation, verifying UUID, content hash, node containment, UTF-8 boundaries, locator and associated asset observations. Deduplicate `(UUID, start_byte, end_byte)` once per feed. Preserve exact identity/navigation tiers; in the remaining hits fuse the normal lexical, surface, structural heading, graph and enabled dense feeds with reciprocal rank fusion `sum(1/(60+rank))`. Apply the half-weight Russian suffix contribution only to units absent from both normal lexical and surface feeds. Use exact rational accumulation before float projection; ties by UUID, byte start/end, node ID. Record per-feed ranks and contribution keys; emit one-based sequential ranks and apply the result limit after fusion.

### Required Interfaces and Contracts

`RetrievalQueries.retrieve(request: RetrievalRequest) -> Result[RetrievalResult]` implements existing strategy with default options; richer `search(request, options)` composes in Task 6. Preserve the legacy `RetrievalProvider.search(RetrievalQuery)` seam. New `VerifiedCitation` sidecar separates note identity, relative path, heading, note span/hash, attachment refs and optional validated original source locator, with version and origin. Populate legacy `EvidenceRef` only when genuinely representable; otherwise use a grounded canonical-note anchor and typed sidecar. Do not turn unanchored page references or unapproved staged input into ranked canonical evidence.

### Requirement Evidence

Original Request → required scope #1–4, HHKR #1/#2/#9; repo ADR 0006 → grounded citations; index matrix C1/C2/C5/C7.

### Error Handling and Logging

Invalid syntax/options `INVALID_ARGUMENT`; stale reference invalidates response (never silently replace with current bytes); unavailable postings produce typed backend error. A functioning search with no evidence returns `NO_EVIDENCE`, plus coverage limitations when applicable. DEBUG feed counts and latency with allowlisted labels; never raw SQL/MATCH, terms, locators or source text.

### Tests

`tests/unit/test_search_tokens.py` and `tests/property/test_search_tokens.py` cover RU/EN, inflection matches/misses, identifier/path exactness, normalization idempotence, Unicode length/caps and literal punctuation. `tests/unit/test_retrieval_queries.py` tests deterministic fusion, ties, filters, drift, and exact CRLF slices. `tests/integration/test_retrieval_index.py` uses the admitted SQL adapter to exercise literal `C++`, `FooBar::read_value`, `архив`/`архивами`, a stem that must not earn a surface rank, equal-score candidates across the SQL cutoff, a valid punctuation-bearing filename, and a shared deadline with no partial evidence response.

### Acceptance Criteria

The same generation produces deterministic, bounded rankings; official source locations verify independently. No model, web service, or dependency outside the admitted backend participates.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_search_tokens.py tests/property/test_search_tokens.py tests/unit/test_retrieval_queries.py tests/unit/test_retrieval_contracts.py` — token, ranking and grounding tests pass.

## Task 4: Add bounded approved graph expansion and path explanations

### Intent

Use the v1-03 graph as a read-only evidence discovery channel, with observable truncation and high-degree resistance.

### Implementation Steps

1. Compose `InMemoryKnowledgeGraph` once per retrieval snapshot from `confirmed_relations()`; reuse the existing `_graph_for` construction via the shared composition path. Preserve typed endpoints, direction and temporal behavior, including the predecessor's supersession validation and exact edge-budget cutoff fix. Reuse the predecessor's `validate_evidence` rules and current/historical distinctions from `inspect_evidence`, supplying the frozen tree and exact pinned observations rather than reparsing to capture a display excerpt. Claim hits require current validated evidence; verified historical details may appear in path explanations but never as current supporting snippets.
2. Add `expand_bounded` returning `ExpansionPage(nodes, edges_examined, partial, reason)` alongside legacy `expand`, sharing the traversal implementation and preserving the legacy bounded prefix. Add optional degree bound to `GraphQuery` (unbounded by degree for existing callers, other existing limits unchanged). Use ordered BFS; cap edge examinations **before filtering**; for direction `both` lazily merge/dedup already-sorted lists rather than concatenating an entire hub. Validate limits before iteration. For search use initial 5 seeds, out direction, 2 hops, 24 scanned adjacency entries per vertex, 100 scanned edges and 32 visited nodes total across seeds. Default search kinds are `references`, `supports`, `depends_on`, `part_of`, `derived_from`; callers may restrict or explicitly select other validated canonical kinds, with `contradicts`/`supersedes` annotated rather than counted as support. Submit at most 8 grounded graph fragments to context, with their cumulative text plus separators capped at a quarter of the available context tokens. Path CLI may raise limits up to 4 hops/64 degree/512 scanned edges/128 nodes. Any cutoff sets `partial`, and when no path was found it yields `budget_exhausted` instead of `no_path`. Maintain prior `incomplete_snapshot` when no path and no cutoff but traversal views were incomplete.
3. On the new route verify both endpoints are present and eligible at the requested reconciliation time before path execution, including self-path. Count the discovered target against the path node cap before returning `found`; if it would exceed the cap, report `budget_exhausted`. Leave the existing route's compatibility behavior for legacy/default `GraphQuery` intact. A found path carries typed steps, directions, evidence IDs and safe evidence status. Rank search graph candidates by hop, seed rank, endpoint and relation ID before fusion; share a single visit/edge budget across seeds. Graph cannot make an unsupported query into a fact.

### Required Interfaces and Contracts

`TypedKnowledgeGraph.path` remains revision-bound `Result[PathResult]`; add a separate bounded-expansion protocol or compatible defaulted extension without requiring the old `expand` callers/fakes to change. Edge candidates, inferred links and staged notes never enter confirmed adjacency. Path projection, caps and evidence status remain distinct from candidate ranking.

### Requirement Evidence

Original Request → required scope #3–4 and HHKR #5; `docs/adr/0008-portable-knowledge-graph.md` and v1-03 graph phase; matrix C3/C4/C7.

### Error Handling and Logging

Bad endpoint/type/date is `INVALID_ARGUMENT`; absent endpoint `NOT_FOUND`; stale view `STALE_REVISION`. DEBUG graph counts/hops/cutoff and elapsed; no IDs, claim text or source excerpts in telemetry.

### Tests

`tests/integration/test_retrieval_graph.py`: use `knowledge-vault` approved two-hop chain and exact evidence IDs; reverse no-path, temporal ineligible self-path, target one node past the cap, missing/stale assets, cycles, high-degree mostly ineligible edges, converging seeds, and cutoff semantics. Extend `tests/property/test_knowledge_graph_bounds.py` for shared budget bounds and deterministic merged adjacency; run the legacy path tests too.

### Acceptance Criteria

Graph paths explain real confirmed edges; bounded prefixes cannot be mistaken for exhaustive negative results; unchanged `kb knowledge graph` semantics pass.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_knowledge_graph.py tests/property/test_knowledge_graph_bounds.py tests/integration/test_knowledge_cli.py tests/integration/test_retrieval_graph.py` — old and new graph contracts pass offline.

## Phase Risks and Mitigations

- Multilingual heuristics can conflate inflections; keep exact channels stronger and publish measured misses.
- Broad MATCH and hub fan-out can dominate runtime; bounded query grammar, deadlines and pre-filter visit counters cap work. No new tokenizer or graph libraries.
- An index row is untrusted until validated; test all literal and capability boundaries before exposing them.

## Phase Completion Checklist

- Tasks 3–4 pass Linux verification with the approved backend and no generative calls.
- Update progress only in `index.md`.
