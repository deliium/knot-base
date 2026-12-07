# Phase 3: Bounded local knowledge graph

Plan: [index.md](index.md)
Tasks: 5–6
Depends on: Phase 2 / Tasks 3–4 (validated snapshot, pinned reads and single-link resolution)

## Objective

Expose deterministic adjacency, candidate review, path explanation and provenance inspection over a fresh validated snapshot. The graph is disposable.

In scope: bounded in-memory graph, resolution and inspection. Out of scope: persistent indices, semantic extraction, lexical/fused retrieval and review or publication execution.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/ports.py` | `GraphExtractionProvider`, `GraphIndex`, `GraphRepository` | Existing foundation protocols; no typed production graph adapter |
| `src/knot_base/domain/records.py` | `CanonicalRef`, `EdgeCandidate`, `GraphBatch` | Legacy foundation types are not promoted to canonical relations |
| `src/knot_base/domain/links.py` | `ResolvedLink`, `resolve_links` | Deterministic observed navigation, not inferred facts |
| `src/knot_base/bootstrap.py` | `ReadAnalysisBundle`, `ApplyBundle` | Concrete graph composition stays on read side only |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/knowledge_graph.py` | create | Graph query values and result contracts |
| `src/knot_base/ports.py` | modify | Add `TypedKnowledgeGraph` read port; preserve foundation protocols |
| `src/knot_base/adapters/knowledge_graph.py` | create | In-memory adjacency, entity matching and bounded traversal |
| `src/knot_base/application/knowledge_queries.py` | create | Snapshot selection, bounded candidate intake and evidence inspection |
| `tests/unit/test_knowledge_graph.py` | create | Traversal, resolution and candidate policy |
| `tests/property/test_knowledge_graph_bounds.py` | create | Determinism, path soundness and work caps |

## Task 5: Build deterministic graph and entity resolution

### Intent
Build the vectorless graph directly from current canonical inputs, with no SQLite adoption.

### Implementation Steps
1. Add `TypedKnowledgeGraph` (`neighbors`, `expand`, `path`) to `ports.py`; represent graph query values in `domain/knowledge_graph.py`. New `InMemoryKnowledgeGraph` consumes revision/digest and immutable confirmed/candidate edge tuples, with no vault path or writer. Index outgoing and incoming by tagged endpoint, sorted `(edge kind, endpoint kind, endpoint ID, relation ID)`. Index claim-to-note separately for UI only. No structural nodes, generated text summaries or inferred similarities in confirmed adjacency.
2. Index titles and aliases by Unicode NFC + casefold with trimmed outer whitespace; keep original labels for displays. Resolve typed input in order: exact validated UUID (no fallback for syntactically UUID-like but missing input), exact wikilink (an explicit broken/ambiguous link never falls back), normalized title, normalized alias. For a wikilink, `application/knowledge_queries.py` requires `origin_note_id`, finds that note in the validated snapshot, and calls Task 4's single-link resolver with its current path and the prebuilt link context; missing or quarantined origin is an error. This keeps raw Markdown/path resolution out of graph adjacency. A single match resolves; ties produce sorted ambiguous candidates, never select a winner. Only after no exact match, return low-confidence normalized prefix matches of at least three characters, sorted by normalized key and UUID; cap at 20 (plus `truncated`), and never merge IDs. Existing note filenames are path/navigation hints only.
3. Document storage-neutral rows for future qualified SQL: `node(kind,id,note_id)` key `(kind,id)`; `edge(id,src_kind,src_id,dst_kind,dst_id,kind,status,epistemic_status,observed_at,valid_from,valid_until,software,version)` key `id`; `edge_evidence(edge_id,evidence_id,ordinal)` key `(edge_id,evidence_id)`; outgoing/incoming composite indexes on typed endpoints, kind and id. Full snapshot materialization/revision replacement only, no shipped SQL schema, import or connection. Supersession, derivation and historical records remain recoverable from canonical JSON. v1-06 owns durable index lifecycle if selected and qualified.

### Required Interfaces and Contracts
- Revision-bound methods take `GraphQuery(at, kinds, direction, as_of, observed_by, software_version, max_depth, max_nodes, max_edges)`; directions `out|in|both`, default `out`; `kinds=()` means all confirmed edge kinds. Reference results include UUID endpoint, relation ID, stored kind, actual direction and evidence IDs. Symmetric relations may be followed in either direction, marked forward/reverse even with default `out`; `in` follows directed inbound. Merge selected adjacency streams in deterministic order, with the traversal direction as final tiebreaker, remove duplicate representations of the same symmetric step, and suppress duplicate BFS visits by tagged endpoint.
- Default temporal selectors omitted means return recorded assertions regardless of time, with an explicit `unfiltered` label. When provided, `as_of` is half-open in validity, `observed_by` is inclusive and unknown observation is excluded, version-specific records match only exact supplied version when the version filter is set (versionless records stay applicable). Apply filters to both relation and claim endpoints. An explicit active supersession is traceable and does not destroy or silently replace earlier assertions; queries retain older versions with supersession annotations when both pass selection.
- Build `O(V + E log E)` time including deterministic sort, `O(V + E)` memory plus bounded indexes. Enforce snapshot budgets from Phase 2; use sorted keys with prefix range lookup, not a full alias scan per request.

### Requirement Evidence
Original Request — HHKR scopes 2–3, 5; Required scope 7–8. `.ai-factory/ROADMAP.md` — separate production index lifecycle v1-06. Index reconciliation covers evidence-backed edges, ambiguity and temporal filters.

### Error Handling and Logging
`STALE_REVISION` for digest/revision mismatch; `NOT_FOUND` for missing endpoint; ambiguous resolution yields explicit candidate results. DEBUG `knowledge_graph_built` with counts and elapsed milliseconds; no note labels, paths, endpoints or raw terms in logs.

### Tests
`tests/unit/test_knowledge_graph.py`: deterministic insertion-order independence, identical headings across notes, alias collisions, duplicate UUID exclusion, temporal cutoff edges, conditioned versions and directionality. Verify storage-neutral rows can represent every supported edge without using a database.

### Acceptance Criteria
Same canonical inputs produce the same graph and explicit resolution outcomes, with no optional runtime dependency.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_knowledge_graph.py tests/architecture/test_port_typing.py` — graph and compatibility checks pass.

## Task 6: Explain paths and inspect inert candidates

### Intent
Give retrieval consumers bounded graph primitives and give users exact evidence on request, with candidates separated from confirmed paths.

### Implementation Steps
1. Implement deterministic BFS from the typed origin; enumerate sorted filtered neighbors, store one predecessor edge per visited endpoint, never revisit endpoints, and reconstruct an ordered shortest path with evidence IDs and traversal direction. `expand` uses the same queue and bounds and returns nodes with depth and explaining edge. A node equal to target yields a zero-hop success.
2. Add application methods `resolve_entity(snapshot, query, origin_note_id)`, `review_candidates(snapshot, endpoint, limit, proposals=())` and `inspect_evidence(snapshot, evidence_id, include_excerpt)`. Accept up to 50 supplied proposals as strict v2 relation envelopes via the CLI's opt-in stdin mode. Accept only `status=inferred` and unreviewed publication, with existing valid endpoints and one or more exact evidence IDs that resolve in the selected snapshot. Reject duplicate IDs across supplied proposals and existing records; return per-candidate refusal codes for invalid evidence/publication, never add a refused item to query results. Accepted proposals appear only in candidate inspection, alongside eligible inert records from the snapshot; candidate results carry evidence IDs for separate `provenance --excerpt` inspection. No inferred or navigation edge reaches the confirmed adjacency.
3. On explicit evidence inspection, reread guarded source or note/archive bytes on the same pinned session, recheck snapshot hash and Phase 1 evidence invariants, and return exact inert plain text only if requested and valid. An unresolved ID, stale live anchor or missing original has an explicit outcome; validated historical excerpts display a historical label. JSON-escape text and render terminal text safely (escape controls without changing the evidence digest); logs never contain it.

### Required Interfaces and Contracts
- Defaults `max_depth=3`, `max_nodes=250`, `max_edges=1_000`; hard caps `8`, `1_000`, `5_000`. Allow depth zero; node and edge caps must be positive integers. Charge each consumed selected-direction adjacency entry before type/time/version filters, including previously visited endpoints. Count the start as visited. A target discovered within all caps wins immediately, including on the exact last permitted node or edge. An exact cap with no additional work is exhaustion of the frontier, not a cutoff. At depth limit, scan under the edge budget for eligible unseen successors without enqueuing; mark cutoff if any remain unseen after BFS. At the node limit skip new admissions and mark cutoff without exceeding the cap. Mark edge cutoff only if an unconsumed entry remains. Report `found` first (possibly `partial=true`), then `budget_exhausted`, then `incomplete_snapshot`, else `no_path`. `neighbors` consumes one expansion and reports truncation when a further eligible result would exceed the fixed 100-item output cap; candidate output caps at 50 (default 20).
- `PathResult(state, steps, scanned_edges, visited_nodes, partial)` with `found|no_path|budget_exhausted|incomplete_snapshot`. No invented steps. Provenance inspection includes anchor/snapshot, attribution, confidence, time context and cited asset status; no automatic excerpts in paths or listings.

### Requirement Evidence
Original Request — HHKR scope 3–4, Required scope 8, and Acceptance criteria. Index reconciliation distinguishes no path, cutoffs, quarantine and inert suggestions.

### Error Handling and Logging
DEBUG `knowledge_graph_query` with operation, bounds, counts and outcome; WARN `knowledge_query_incomplete` with reason code. Reject invalid caps with `INVALID_ARGUMENT`. On new snapshot mismatch do not reuse graph objects implicitly. Treat all candidate/excerpt content as data, with no shell, provider or network execution.

### Tests
Add exact examples in `tests/unit/test_knowledge_graph.py` and deterministic Hypothesis graph permutations in `tests/property/test_knowledge_graph_bounds.py`: directed and symmetric edges, cycles, no path, zero hops, equal shortest paths, exact final slot success, cap equality versus omitted frontier, high-degree filtered entries, partial snapshot plus cutoff, stale revision, missing archive, origin-relative and ambiguous links, duplicate proposal ID, and no candidate promotion.

### Acceptance Criteria
Explained paths contain only edges in the confirmed snapshot; an inferred candidate is inspectable with exact evidence but excluded from those paths.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_knowledge_graph.py tests/property/test_knowledge_graph_bounds.py tests/architecture/test_retrieval_boundaries.py` — graph bounds and read capability checks pass.

## Phase Risks and Mitigations
- BFS explosion and popularity bias: stable ordering and explicit node/hop/scan caps; no ranking by similarity.
- Licensing and security: stdlib graph only; no SQLite, Graphiti, Neo4j, embedding client or external graph runtime. Adapter has no vault, filesystem, or write capability.

## Phase Completion Checklist
- Verify both task commands and ensure current `GraphRepository` users remain compatible.
- Offline checkpoint: explain a two-hop confirmed path, a budget cutoff, and an inert candidate from the same in-memory specimen.
- Update Tasks 5–6 in `index.md` only after verification.
