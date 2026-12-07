# Phase 5: HHKR foundation contracts (retrofit)

Plan: [index.md](index.md)\
Tasks: 13–18\
Depends on: Phase 3 / Tasks 5, 7 and the verified foundation in Tasks 1–12

## Objective

Reconcile the existing v1-01 foundation with the Hierarchical Hybrid Knowledge
Retrieval (HHKR) requirements so v1-02–v1-08 can implement without another foundation
rewrite. Add contracts, pure validation, fixtures and documentation only. Production
parsing, tree building, graph extraction, retrieval, context assembly, compiler and
writer behavior remain owned by later plans.

## Current-Code Evidence

| Path | Existing evidence | Gap |
|---|---|---|
| `src/knot_base/domain/identity.py` | `NoteId`, `ContentHash`, `Revision`, `VaultRelativePath`, `VaultFingerprint` and source/chunk namespaces | No derived structural-node namespace |
| `src/knot_base/domain/records.py` | `ByteSpan`, `SectionLabel`, `EvidenceRef`, `ParsedDocument`, `Edge`, `SearchHit`, `EmbeddingRequest` | No document tree, grounded candidate/result, context budget or embedding model metadata |
| `src/knot_base/ports.py` | Provider protocols, separate `DocumentParser` and `RetrievalProvider` | No structural/lexical/semantic/graph index protocols, retrieval strategy or context builder |
| `src/knot_base/bootstrap.py` | Read/review/apply bundles; optional embeddings and LLM | No optional HHKR components |
| `tests/architecture/test_write_boundary.py` | Layer and writer-boundary enforcement | No explicit parser/retrieval/provider writer check or HHKR purity check |
| `docs/architecture.md`, `docs/adr/` | ADRs 0001–0005 and proposed v1 graph | No recorded note-versus-structure, index or retrieval decision |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/identity.py` | Modify | Add the derived `StructuralNodeId` namespace without touching `NoteId`. |
| `src/knot_base/domain/structure.py` | Create | `SourceSpan`, `AssetHash`, `StructuralNode`, `DocumentTreeEdge`, `DocumentTree`, deterministic node-id helper and newline detection. |
| `src/knot_base/domain/indexes.py` | Create | `IndexKind`, `IndexFingerprint` and invalidation behavior. |
| `src/knot_base/domain/retrieval.py` | Create | `RetrievalCandidate`, `RetrievalResult`, `RetrievalRequest`, `RetrievalCapabilities`, `AdaptiveRetrievalPolicy` and L0–L3 helpers. |
| `src/knot_base/domain/context.py` | Create | `ContextBudget`, `ContextExpansionPolicy`, `ContextSegment`, `ContextRequest`, `ContextBundle`, tokenizer fallback, span overlap and deduplication helpers. |
| `src/knot_base/domain/records.py` | Modify | Embedding model/version/pooling metadata, `EmbeddingModelInfo` and `ProviderManifest`. |
| `src/knot_base/ports.py`, `src/knot_base/bootstrap.py`, `tests/fakes.py` | Modify | Index/retrieval/context Protocols, embedding model-info method and optional read/analysis components. |
| `tests/unit/test_structure.py`, `test_indexes.py`, `test_retrieval_contracts.py`, `test_context_contracts.py`, `tests/architecture/test_retrieval_boundaries.py` | Create | Contract, property, negative and boundary tests. |
| `docs/adr/0006-hierarchical-retrieval-contracts.md`, `docs/architecture.md`, `.ai-factory/ARCHITECTURE.md`, `.ai-factory/DESCRIPTION.md` | Create/Modify | Record the decision and downstream ownership. |

## Task 13: Define canonical-note versus structural-node identity and document tree contracts

### Intent

Make the canonical note identity and a note's derived internal hierarchy separate,
versioned and validated before any parser or index is implemented.

### Implementation Steps

1. In `domain/identity.py` add `StructuralNodeId = NewType("StructuralNodeId", str)`.
   Keep `NoteId` as the canonical frontmatter UUIDv4; never derive `NoteId` from a
   filename, path, structural node or index key.
2. In `domain/structure.py` define frozen, slotted values:
   - `SourceSpan(start_byte, end_byte, start_line, end_line, start_column, end_column)`
     as a nonempty half-open range. Document byte offsets as 0-based UTF-8 bytes, lines
     as 1-based and columns as 0-based Unicode code points.
   - `AssetHash(path: VaultRelativePath, content_hash: ContentHash)` for referenced
     assets in index invalidation.
   - `StructuralNode(node_id, note_id, parent_id, node_type, heading_path, span,
     content_hash, ordinal, block_kind)`. `node_type` is `document`, `section` or
     `block`; blocks use the known block-kind set covering paragraphs, headings,
     tables, code, formulas, images, Mermaid diagrams, callouts, lists, quotes,
     citations, links, attachments and raw content.
   - `DocumentTreeEdge(parent_id, child_id, ordinal)` and `DocumentTree(schema_version,
     note_id, raw_hash, parser_version, newline_style, root_id, nodes, edges,
     asset_hashes)`.
3. `DocumentTree.__post_init__` must fail closed on: unsupported schema, empty parser
   version, unknown newline style, empty node list, duplicate node ids, missing or
   multiple document roots, cross-note nodes, missing parents, self-parenting,
   duplicate child edges, edge/child ordinal disagreement, duplicate sibling ordinals,
   missing non-root parent edges, cycles and unsorted/duplicate asset hashes.
4. Add `derive_structural_node_id` hashing a versioned payload over note id, parent id,
   node type, ordinal, heading path and content hash. It is deterministic for identical
   inputs, but edits, re-parenting or ordinal changes may invalidate it; do not promise
   universal stability. It must never mutate or replace a note UUID.
5. Add `detect_newline_style(raw)` returning `none`, `lf`, `crlf` or `mixed` directly
   from bytes without decoding or normalizing. Provide `DocumentTree.children`,
   `siblings` and `node` helpers with deterministic ordinal order.
6. Add `tests/unit/test_structure.py`: UUID4 validation without path coupling,
   deterministic derived ids and note-identity preservation, duplicate node and
   cross-note rejection, missing-parent and edge disagreement, cycle rejection, ordered
   children/siblings, unsorted asset hashes, UTF-8 byte-versus-codepoint spans, LF/CRLF
   detection and immutability.

### Required Interfaces and Contracts

- `StructuralNodeId` is derived index data and is never written into Markdown. No index
  operation may change a note's canonical UUID.
- Document hierarchy edges are parent-child only. Siblings are derived from the shared
  parent; they are not knowledge-graph relations.
- Spans are source positions over immutable bytes. Parsing does not normalize CRLF or
  Markdown content.

### Error Handling and Logging

Construction raises `ValueError` with a safe contract message for invalid trees. No
domain module logs, prints or formats source text.

### Tests

`.venv/bin/python -m pytest -q tests/unit/test_structure.py`.

### Acceptance Criteria

A valid tree exposes ordered children/siblings; malformed, cross-note or cyclic trees
are rejected at construction; multi-byte and CRLF input remain representable.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_structure.py` and
`.venv/bin/python -m mypy src/knot_base`.

## Task 14: Define derived index protocols and invalidation fingerprints

### Intent

Fix the storage-independent index contracts so later plans can choose a qualified
implementation without changing retrieval code or treating an index as canonical.

### Implementation Steps

1. In `domain/indexes.py` define `IndexKind` (`structural`, `lexical`, `semantic`,
   `graph`), `Pooling`, `INDEX_SCHEMA_VERSION = 1` and frozen `IndexFingerprint`.
2. `IndexFingerprint` carries schema version, index kind, index version, parser version,
   note id, note content hash, sorted unique referenced asset hashes and, for semantic
   indexes only, embedding model, model version, dimensions and pooling. Reject
   incomplete semantic metadata, embedding metadata on non-semantic indexes, invalid
   dimensions, unsorted/duplicate asset hashes and unknown schema/kind.
3. Add `IndexFingerprint.is_stale(current)`: equal fingerprints are reusable; any
   difference in schema, index/parser version, note bytes, asset bytes or embedding
   metadata is stale. Comparing different index kinds is a contract error.
4. In `ports.py` add `StructuralIndex` (`load`, `store`, `fingerprint`),
   `LexicalIndex.search`, `SemanticIndex.search`/`model_info` and `GraphIndex`
   (`neighbors`, `replace_derived`). Keep `GraphRepository` as a compatible name that
   extends `GraphIndex`. Do not add a required vector database or embedding model.
5. Add `tests/unit/test_indexes.py` for invalidation by each input, semantic metadata
   requirements, forbidden embedding metadata on other index kinds, cross-kind
   comparison and asset-hash ordering.

### Required Interfaces and Contracts

- Every index is derived, versioned, implementation-agnostic and rebuildable under XDG
  cache. None is authoritative; canonical vault content wins if an index lags.
- `StructuralIndex` stores `DocumentTree` values, never canonical Markdown writes.
- `GraphIndex` is the cross-note typed knowledge graph, not the document hierarchy.

### Error Handling and Logging

Invalid fingerprints raise `ValueError`; stale reuse is represented by comparison, not
by silently mixing versions. Index adapters return `Result[...]`; they log no note text.

### Tests

`.venv/bin/python -m pytest -q tests/unit/test_indexes.py`.

### Acceptance Criteria

Every material index invalidation input changes the fingerprint; semantic-only metadata
cannot leak into lexical/structural/graph fingerprints.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_indexes.py` and
`.venv/bin/python -m mypy src/knot_base`.

## Task 15: Define grounded retrieval results and adaptive L0–L3 policy

### Intent

Prevent ungrounded citations and make optional generative retrieval an explicit,
bounded capability rather than a silent default.

### Implementation Steps

1. In `domain/retrieval.py` define `RetrievalLevel`, `EvidenceOrigin`,
   `RetrievalPath`, `RetrievalResultType` and `RETRIEVAL_SCHEMA_VERSION = 1`.
2. Define frozen `RetrievalCandidate` with owner `note_id`, `note_content_hash`, derived
   `node_id`, `span`, `result_type`, finite `score`, nonnegative `rank`, selected
   `path`, `origin` and optional source `EvidenceRef`. Require source evidence when
   `origin == "source_original"`. Add `is_synthetic`.
3. Define frozen `RetrievalRequest` (query, limit, revision, level, relation types) and
   `RetrievalResult` (schema, query, revision, level, ranked candidates, explicit
   `abstained` flag and diagnostics). Reject an empty non-abstaining result, an
   abstention with candidates, an abstention without diagnostics, duplicate ranks and
   unsorted ranks.
4. Define `RetrievalCapabilities(llm_available, semantic_index_available)` and
   `AdaptiveRetrievalPolicy(max_level, allow_llm)`. `supports()` must return true for
   L0/L1 without any model, require explicit LLM opt-in plus an available model for
   L2/L3, and require a semantic index for L3. `escalate()` allows exactly one level at
   a time, never downgrades, and returns `POLICY_DENIED`, `UNAVAILABLE` or
   `INVALID_ARGUMENT` with the application error taxonomy.
5. In `ports.py` add `RetrievalStrategy.retrieve(request) -> Result[RetrievalResult]`
   as the HHKR facade. Keep the existing low-level `RetrievalProvider.search` for
   lexical/vectorless adapters. Do not make L2/L3, PageIndex, QMD or an LLM mandatory.
6. Add `tests/unit/test_retrieval_contracts.py` for L0/L1 LLM-free behavior, default
   L1 gating, explicit L2/L3 opt-in, semantic-index gating, single-step escalation,
   no downgrade, grounded candidates, finite scores, abstention and rank ordering.

### Required Interfaces and Contracts

- Every candidate carries a note UUID, derived node id and source span; a citation
  cannot be emitted without them.
- A semantic similarity score is not evidence of a canonical relation.
- L2/L3 may be absent; they never bypass context budgets or approval boundaries.

### Error Handling and Logging

Use `Err` with stable codes for unavailable/denied escalation. Domain code stores
queries as data only and never logs them verbatim.

### Tests

`.venv/bin/python -m pytest -q tests/unit/test_retrieval_contracts.py`.

### Acceptance Criteria

L0/L1 retrieval is available in a process with no LLM and no embeddings; L2/L3 remain
optional and gated; empty evidence produces explicit abstention.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_retrieval_contracts.py`.

## Task 16: Define context budget, expansion limits and deduplication contracts

### Intent

Bound context assembly before implementation so later retrieval cannot grow unbounded,
double-count overlapping spans or let synthetic summaries displace evidence.

### Implementation Steps

1. In `domain/context.py` define a `TokenCounter` Protocol and deterministic
   `CodepointTokenCounter(name="codepoint-fallback-v1")`. No downloaded tokenizer is
   required.
2. Define strict frozen `ContextBudget(max_tokens, max_bytes, max_characters,
   reserve_tokens, tokenizer)`: all maxima positive, reserved tokens nonnegative and
   below the token maximum, tokenizer name nonempty, and `measure(text)` returning
   token, UTF-8 byte and character counts.
3. Define `ContextExpansionPolicy` with parent/sibling/child toggles, bounded structural
   depth, graph depth, graph candidate limit and allowed relation types.
4. Define `ContextSegment`, `ContextRequest` and `ContextBundle`. A bundle must reject
   usage above any budget maximum, an empty non-abstaining context, an abstention with
   segments and an abstention without diagnostics.
5. Add `EVIDENCE_PRIORITY`/`evidence_priority()` so canonical notes and source
   originals outrank derived index text, which outranks synthetic summaries. Add
   `spans_overlap()` and `deduplicate_segments()` that drop overlapping parent/child
   spans deterministically while preserving the higher-priority original evidence.
6. In `ports.py` add `ContextBuilder.build(request) -> Result[ContextBundle]`. Ship no
   production builder in v1-01.
7. Add `tests/unit/test_context_contracts.py` for strict budget validation, fallback
   measurement, expansion bounds, evidence priority, overlap deduplication, bundle
   overflow, explicit abstention and request validation.

### Required Interfaces and Contracts

- v1-01 provides interfaces and fixtures only; v1-04 implements context assembly.
- Budgets apply to bytes, characters and tokens; no path may silently truncate or
  exceed them.
- Structural/graph expansion is bounded by depth, candidate count and relation types.

### Error Handling and Logging

Invalid budgets and bundles raise `ValueError`. Context modules never log segment text
or query text.

### Tests

`.venv/bin/python -m pytest -q tests/unit/test_context_contracts.py`.

### Acceptance Criteria

Over-budget and silent-empty bundles are impossible to construct; overlapping spans
deduplicate with evidence priority; L0–L3 requests share the same budget policy.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_context_contracts.py`.

## Task 17: Record provider metadata boundaries and the HHKR ADR

### Intent

Make optional provider identity, model metadata and downstream ownership explicit
without adding a parser, model, database or network client to the foundation.

### Implementation Steps

1. Extend `EmbeddingRequest` with `model_version`, `pooling` and `normalize`, defaulted
   for compatibility. Add `EmbeddingModelInfo(model_id, model_version, dimensions,
   pooling, runtime, license_id, max_input_tokens)` and `ProviderManifest(name,
   version, license_id, kind, offline, requires_network)`.
2. Add `EmbeddingProvider.model_info()` and `LocalEmbeddingProvider` in `ports.py`.
   Update `UnavailableEmbeddingProvider` and `tests/fakes.py`; update
   `ReadAnalysisBundle`/`compose_read_analysis` with optional `structural`, `lexical`,
   `semantic`, `retrieval_strategy` and `context_builder` fields that default to
   `None`.
3. Keep `DocumentParser` and retrieval separate. Document that PageIndex is an optional
   hierarchical retrieval adapter, not a required PDF parser, and that QMD-like FOSS
   search modules are optional `RetrievalProvider` implementations. No provider becomes
   mandatory; explicitly requesting an absent one returns `UNAVAILABLE`.
4. Write `docs/adr/0006-hierarchical-retrieval-contracts.md` with context, decisions,
   rejected alternatives, consequences, security/privacy rules and the v1-02–v1-08
   ownership table. Update `docs/architecture.md`, `.ai-factory/ARCHITECTURE.md` and
   `.ai-factory/DESCRIPTION.md` with the same facts.
5. Add `tests/architecture/test_retrieval_boundaries.py`: new domain modules import no
   runtime/ports/application/logging/os/pathlib, parser/retrieval/context/index
   protocols cannot reference `ChangeApplier`/`ApprovalGateway`/`ApplyPermit`, parser
   and retrieval remain separate interfaces, optional HHKR components default to
   `None`, and domain modules do not print or log text.

### Required Interfaces and Contracts

- Model identity includes version, dimensions and pooling; runtime is `local` or
  `remote`; license id is required.
- A network provider cannot claim offline operation. Optional providers never become
  required for L0/L1 or offline tests.
- Parser and retrieval are distinct interfaces with no writer, approval or filesystem
  capability.

### Error Handling and Logging

Missing optional providers return `UNAVAILABLE`. Domain modules must not log source,
query, model or provider text.

### Tests

`.venv/bin/python -m pytest -q tests/architecture/test_retrieval_boundaries.py`.

### Acceptance Criteria

Provider metadata is complete enough for later qualification; no optional provider or
writer capability leaks into the read/analysis bundle; ADR 0006 records downstream
ownership.

### Verification

`.venv/bin/python -m pytest -q tests/architecture/test_retrieval_boundaries.py` and
`.venv/bin/python -m mypy src/knot_base tests/fakes.py`.

## Task 18: Reconcile HHKR foundation verification and downstream handoff

### Intent

Prove the retrofit is complete, offline-safe and non-breaking, and leave the next plan a
clean foundation.

### Implementation Steps

1. Run Ruff check/format, strict mypy, the full offline test suite and the wheel build.
2. Re-run the installed CLI smoke (`kb --help`, `kb version`, `kb doctor --json`) and
   confirm no new runtime dependency, SQLite load, network call or vault write.
3. Run the dependency/licence gate in the same mode used by the existing CI. No new
   package or model is admitted by this retrofit; a missing operator wheelhouse is a
   NOT RUN environment limitation, not a PASS.
4. Confirm `git status` shows only expected source/test/docs/plan changes; preserve
   unrelated edits. Do not create branches, worktrees, PRs, rebase, reset or push.
5. Update only the true checkboxes in `index.md`. Record PASS/PARTIAL/NOT RUN evidence
   for each requirement and identify the exact next command for
   `v1-02-vault-source-ingestion` planning. Do not claim HHKR retrieval works.

### Required Interfaces and Contracts

- The foundation remains a safe Linux CLI with derived-only indexes and no canonical
  writer reachable from parser/retrieval/provider interfaces.
- v1-02 can consume `DocumentTree`, `SourceSpan`, `StructuralNodeId` and `IndexFingerprint`
  without changing their meaning.

### Error Handling and Logging

Report unavailable environment prerequisites as NOT RUN with the exact command. Never
assert an unavailable gate ran.

### Tests

Full suite: `.venv/bin/python -m pytest -q`; static:
`.venv/bin/python -m ruff check src tests tools`,
`.venv/bin/python -m ruff format --check src tests tools`,
`.venv/bin/python -m mypy`; build:
`.venv/bin/python -m build --no-isolation --outdir /tmp/opencode/dist-v1-01`.

### Acceptance Criteria

All executable local gates pass; the plan, ADR, code and tests agree; no new dependency,
network requirement, SQLite use or canonical write exists; downstream ownership is
documented.

### Verification

Run every command above and record exact results. A clean offline Linux test must still
show the foundation models, boundaries and CLI working.

## Phase scope, performance and security

- In scope: pure domain contracts, Protocols, validation helpers, tests and docs. Out of
  scope: Markdown parsing/tree building, index population, embeddings inference, graph
  extraction, retrieval/context execution, compiler, writer, approval UI, sync.
- Validation is linear in nodes/edges/candidates and bounded by declared maxima
  (1,000 change operations, 10,000 mappings, 1 MiB manifest, 10,000 retrieval/context
  candidates, 16 structural depth, 8 graph depth).
- Risks: structural identity mistaken for canonical identity; semantic scores mistaken
  for relations; optional providers becoming mandatory; unbounded context; untrusted
  text leaking into logs. Tests and the ADR fix each boundary.

## Phase Completion Checklist

- Tasks 13–18 satisfy their gates on `main`; no canonical vault bytes changed.
- Update only `index.md` for task progress and record verified outcomes.
