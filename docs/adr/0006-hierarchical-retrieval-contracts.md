# ADR 0006 — Hierarchical hybrid retrieval foundation contracts

- Status: Accepted
- Date: 2026-12-07

## Context

The foundation already fixes canonical note identity, approval and the write boundary,
but it does not separate a note's internal hierarchy from the cross-note knowledge
graph, nor does it define retrieval, index, context or adaptive-escalation contracts.
Later plans must implement Hierarchical Hybrid Knowledge Retrieval (HHKR) without
reworking those seams. Retrieval must remain derived, local and rebuildable; no
PageIndex, Qdrant, RAPTOR, LangGraph, Langfuse, external graph database or generative
LLM may be mandatory for the L0/L1 baseline.

## Decision

1. **Canonical identity versus structural identity.** `NoteId` remains the canonical
   UUIDv4 from note frontmatter. A derived `StructuralNodeId` is a separate namespace
   and is never written into Markdown. `StructuralNode` references its owning
   `note_id`, `parent_id`, `node_type`, `heading_path`, `SourceSpan` and `content_hash`.
   `derive_structural_node_id` is deterministic for identical inputs, but edits,
   re-parenting or ordinal changes may invalidate it. No indexing operation may mutate
   a canonical note UUID.
2. **Document hierarchy.** `DocumentTree` is a versioned structural document with one
   document root, ordered parent-child `DocumentTreeEdge` values, an acyclic
   parent chain and navigable `children()`/`siblings()` helpers. `SourceSpan` keeps
   UTF-8 byte offsets separate from 1-based line and 0-based Unicode columns so
   multibyte text and CRLF/LF input stay representable. Block kinds cover tables,
   attachments, links, Mermaid diagrams, formulas, callouts and fenced code without
   rewriting Markdown.
3. **Two graph domains.** `DocumentTreeEdge` describes internal parent-child order.
   The cross-note typed knowledge graph is `GraphIndex`/`GraphRepository` over note
   UUIDs, relation provenance and evidence. A semantic similarity score is never
   evidence of a canonical relationship and cannot create one.
4. **Derived indexes.** `StructuralIndex`, `LexicalIndex`, `SemanticIndex` and
   `GraphIndex` are implementation-agnostic Protocols. `IndexFingerprint` records the
   schema, index and parser versions, note content hash, referenced asset hashes and,
   only for semantic indexes, embedding model/version/dimensions/pooling. Any mismatch
   invalidates reuse. All indexes are locally rebuildable and none is authoritative.
5. **Grounded retrieval.** `RetrievalCandidate` always carries the owner note UUID,
   node id, source span, result type, score, rank, retrieval path, evidence origin and
   optional source `EvidenceRef`. `RetrievalResult` rejects silently empty output:
   absent evidence must be an explicit abstention with diagnostics. Synthetic summaries
   are labelled and never outrank original evidence.
6. **Context and budgets.** `ContextBuilder` receives `ContextRequest` with a strict
   `ContextBudget` (tokens, bytes and characters, plus reserved tokens) and a defined
   codepoint tokenizer fallback. `ContextExpansionPolicy` bounds parent/sibling/child
   expansion plus graph depth, candidate count and relation types.
   `deduplicate_segments` removes overlapping parent/child spans while preferring
   canonical or original evidence over synthetic summaries. Foundation scope is the
   interface and pure validation only.
7. **Adaptive levels.** `AdaptiveRetrievalPolicy` exposes `L0_DIRECT`,
   `L1_STRUCTURAL`, `L2_REASONING` and `L3_DEEP`, allows one bounded escalation step,
   and requires explicit LLM opt-in for L2/L3 plus a semantic index for L3. L0/L1 must
   work without any generative model. Optional levels cannot bypass budgets,
   authorization or the offline baseline.
8. **Provider boundaries.** Embedding requests and `EmbeddingModelInfo` record model
   id, version, dimensions, pooling, local/remote runtime, license and input limit.
   `LocalEmbeddingProvider` marks offline inference. `DocumentParser` and retrieval
   are separate interfaces. PageIndex is an optional hierarchical retrieval adapter,
   not a required PDF parser. QMD and similar FOSS search modules are optional
   `RetrievalProvider` implementations. `ProviderManifest` records optional-provider
   license and network posture.
9. **Security and privacy.** Untrusted note, source and model text is inert data.
   Domain retrieval/context modules do not log or print text, cannot import runtime,
   ports, application or writer capabilities, and cannot escape a configured root.
   Absent evidence becomes a diagnostic abstention, never fabricated context.

## Downstream ownership

| Plan | Owns | Must not be pre-implemented in v1-01 |
|---|---|---|
| `v1-02` | Rich Markdown AST/parser and structural tree construction, spans and block fidelity | Production parser, tree builder, index population |
| `v1-03` | Cross-note semantic graph extraction and provenance | Graph extraction, embeddings, semantic relations |
| `v1-04` | HHKR L0-L3 retrieval orchestration, context assembly and ranking | Working retrieval/context implementations |
| `v1-05` | Compiler, proposals and preservation mappings | Knowledge compiler behavior |
| `v1-06` | Production writer, journal, recovery and approval UI | Any canonical vault write |
| `v1-07` | Evaluation, golden retrieval metrics and optional provider qualification | Evaluation harness, model adoption |
| `v1-08` | Sync, release and multi-device qualification | Git cache/sync behavior |

## Rejected alternatives

- **Reusing note UUIDs as structural node ids.** Conflates canonical identity with
  disposable index data and invites UUID writes into Markdown headings.
- **One mixed graph for hierarchy and semantics.** Similarity edges would be mistaken
  for approved knowledge relations.
- **A mandatory vector database or embedding model.** Breaks the offline/FOSS
  baseline and the licence gate.
- **Silent empty search results.** Users cannot distinguish "no evidence" from a
  failed or incomplete retrieval; explicit abstention is required.
- **Unbounded parent/child expansion.** Overlapping spans and synthetic summaries
  would consume budget and displace original evidence.

## Consequences

- v1-02 can build the AST and structural tree against fixed contracts without another
  foundation rewrite.
- v1-03 and v1-04 can implement graph extraction, indexes and retrieval behind the
  Protocols; optional providers remain absent by default.
- Existing `GraphRepository`, `RetrievalProvider` and `EmbeddingProvider` names remain
  compatible; `GraphRepository` now extends `GraphIndex`, and embedding providers must
  report model metadata.
- No new runtime dependency, database, network client or canonical writer is added.

## Evidence

`src/knot_base/domain/structure.py`, `indexes.py`, `retrieval.py`, `context.py`,
`src/knot_base/ports.py`, `tests/unit/test_structure.py`, `test_indexes.py`,
`test_retrieval_contracts.py`, `test_context_contracts.py`,
`tests/architecture/test_retrieval_boundaries.py`.
