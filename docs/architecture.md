# Knot Base — Foundation Architecture

## Purpose

This document fixes the ownership, trust and dependency model for the v1 program.
It is implemented by the foundation code in `src/knot_base` and expanded by later
plans without changing these boundaries.

## Layering

```text
                 +---------------------------+
                 |        cli / edges        |  argparse, output projection
                 +-------------+-------------+
                               |
                 +-------------v-------------+
                 |   application use cases   |  workflow, orchestration
                 +-------------+-------------+
                               |
                 +-------------v-------------+
                 |      ports (Protocols)    |  Provider contracts
                 +-------------+-------------+
                               |
                 +-------------v-------------+
                 |      domain values        |  stdlib-only, pure
                 +---------------------------+

  runtime/*  (Linux XDG, safe reads, diagnostics)  implement edges/ports
  bootstrap.py  is the only composition root
  adapters/*  implement ports and import inward only
```

Dependency direction is enforced by `tests/architecture/test_write_boundary.py`:

- `domain` imports only the Python standard library and `knot_base.domain`.
- `ports` imports `domain` (and stdlib typing helpers).
- `application` imports `domain` and `ports`.
- `runtime` may import `domain`; it must not import adapters or application.
- `cli` and `bootstrap` are edges; only `bootstrap` binds concrete adapters.
- `adapters` import `domain`, `ports` and `runtime` only; they never import
  `application`, `cli` or tests.
- Exactly one adapter, `knot_base.adapters.derived_store`, may perform raw filesystem
  writes, and only under XDG cache/data. It cannot receive a vault root, a `ChangeSet`,
  an `ApplyPermit` or an approval capability.
- Providers and repositories never receive a vault root handle or an unrestricted
  filesystem writer.

## Ownership of durable data

| Data | Owner | Storage | Committed to Git |
|---|---|---|---|
| Canonical notes | `ChangeApplier` only | vault Markdown/YAML | yes |
| Attachments and originals | `ChangeApplier` (archive operation) | vault attachments / `.knowledge/originals/` | yes |
| Approved policy, decisions, relations, source mappings | `ChangeApplier` (metadata operation) | `.knowledge/` portable JSON | yes |
| Staged input | `SourceStore` | XDG data (unapproved) | no |
| Proposals and review drafts | `ProposalStore` | XDG data | no |
| Indices, caches, vectors | `GraphRepository` / `CacheStore` | XDG cache | no |
| Structural trees, lexical/semantic/graph indexes | future `StructuralIndex` / `LexicalIndex` / `SemanticIndex` / `GraphIndex` adapters | XDG cache | no |
| Locks, recovery journals, queues | future writer/job runtime | XDG data | no |
| Logs and audit records | `AuditStore` | XDG state | no |
| Optional private results repo | future `CacheStore` backend | separate immutable Git repo | not authoritative |

The canonical vault always wins when runtime state lags or is lost.

## v1-02 vault ingestion

- `domain/vault.py`, `diagnostics.py`, `limits.py`, `markdown.py`, `frontmatter.py`,
  `markdown_scanner.py`, `inline.py`, `tree_builder.py`, `segmentation.py`, `manifest.py`,
  `incremental.py`, `links.py`, `identity_report.py`, `sources.py`, `checkpoint.py`,
  `git.py` are pure derived-data contracts.
- `adapters/vault_scan.py`, `markdown_parser.py`, `derived_store.py`,
  `structural_store.py`, `source_store.py`, `importers.py`, `note_reader.py`,
  `git_probe.py` implement ports and import inward.
- `application/inventory.py`, `structure.py`, `links_report.py`, `identity_plan.py`,
  `source_import.py`, `maintenance.py` orchestrate read-only scans.
- `kb vault inspect|parse|structure|ids` and `kb source import` project these contracts.
  No command writes the vault. Structural artifacts and drafts are XDG-only.
- v1-03 owns the cross-note graph and broader source pipeline; v1-04 retrieval; v1-05
  reviewed application.

## End-to-end contract
1. **Select and stage.** A user explicitly selects a local source. Bytes are hashed
   and staged under XDG data. Nothing is fetched unless the user has opted in.
2. **Parse inertly.** A bounded parser receives `SourceRef` and bytes, verifies the
   digest, and returns inert `ParsedDocument` blocks plus attachment references.
   There is no code execution, active HTML, external entity expansion or network I/O.
3. **Analyze.** Analyzers and graph extraction produce issues, evidence references and
   candidate relations. They may read the vault snapshot at a pinned `Revision`.
4. **Compile.** `KnowledgeCompiler` combines source evidence, the pinned revision and
   the policy digest into zero or more draft ChangeSets. It never mutates canonical
   content.
5. **Review.** A human sees the operation list, evidence coverage and preview derived
   from hashed proposal bytes. A blocking issue prevents submission.
6. **Authorize.** `PermitVerifier` checks the recorded review decision, the exact
   change digest, permission scope, trusted session challenge and the live checkout
   binding (fingerprint, device, inode). It issues an opaque in-process permit.
7. **Apply.** `ChangeApplier` is the sole canonical writer. It re-verifies permit origin
   and binding, claims the decision exactly once, checks preconditions and staged blob
   hashes, then writes with durable preimages and journaling (implemented by v1-06).
8. **Index.** Only after a successful apply may the disposable index be rebuilt from
   the new canonical revision.

## Worked example: splitting a long article

An existing note `History/Long Essay.md` is 60 KB and contains a table, an image
embed, a Mermaid diagram, inline formulas and citations.

- The compiler proposes `Create History/Part One.md` and `Create History/Part Two.md`
  plus `Archive` of the original into `.knowledge/originals/` (or an approved archive
  path), with `EvidenceMapping` entries for every block.
- A `Replace` of the original note is *not* silently used; a move/archive keeps the
  original bytes available. New notes get new UUIDv4 values.
- The reviewer inspects: every table cell, the image attachment reference, the
  diagram source, formulas, citation text and the omission list. Hashes prove bytes;
  the human judges meaning and editorial quality.
- On approval, the applier verifies the original preimage digest, destination absence
  and staged blob digests. It writes both notes, archives the original and records the
  mapping. A partial failure leaves `RECOVERY_REQUIRED` and retains preimages.
- If the base revision, Git HEAD, original UUID/bytes or destinations changed after
  review, the permit is invalid and a fresh proposal is required.

## v1 dependency graph (proposed coordination contract)

Only slot 01 exists in this repository today. Slots 02–08 are a proposed contract;
each must verify its actual predecessor artifacts before implementation.

| Slot | Depends on | Owns |
|---|---|---|
| **01** `v1-01-project-foundation-architecture` | — | Offline package/CLI, typed ports, guarded reads, approval proof, fixtures, ADRs |
| **02** Vault identity and Obsidian format | 01 | Read-only inventory, lossless metadata/ID diagnostics, migration drafts |
| **03** Sources and parsing | 01, 02 | Local staging, bounded inert parsers, provenance contracts |
| **04** Compiler and proposals | 02, 03 | Offline analysis, preservation mapping, typed restructure/link drafts |
| **05** Review, apply and recovery | 02, 03, 04 | Human confirmation, sole production writer, journal/recovery |
| **06** Rebuildable lexical and graph index | 02, 04, 05 | Vectorless search/graph, revision-tagged incremental rebuild |
| **07** Optional provider integrations | 03, 04, 06 | Opt-in embeddings/LLM, consent, inert output, offline baseline intact |
| **08** Local Git convergence and v1 qualification | 05, 06, 07 | Multi-device simulation, divergence handling, final acceptance |

## Hierarchical hybrid retrieval contracts (foundation)

The canonical note identity and the runtime's derived structure are deliberately
separate namespaces. A note's frontmatter UUIDv4 is `NoteId`. A `StructuralNode`
inside a `DocumentTree` has a derived `StructuralNodeId` and references its note,
parent, node type, heading path, source span and content hash. No indexing operation
writes an index identifier or mutates a UUID in Markdown.

- `DocumentTree` preserves ordered parent-child sections, blocks and source spans
  (UTF-8 byte offsets plus Unicode line/column anchors). It models tables, attachments,
  links, Mermaid, formulas, callouts and fenced code as block kinds without rewriting
  Markdown.
- `DocumentTreeEdge` is the internal hierarchy. The cross-note typed knowledge graph is
  `GraphIndex`/`GraphRepository` over `NoteId`, evidence and provenance. Semantic
  similarity never asserts a canonical relationship.
- `StructuralIndex`, `LexicalIndex`, `SemanticIndex` and `GraphIndex` are derived,
  versioned and rebuildable. `IndexFingerprint` invalidates reuse on a change to schema,
  index or parser version, note bytes, referenced asset bytes or embedding model
  metadata.
- `RetrievalCandidate`/`RetrievalResult` carry owner note UUID, node id, span, rank,
  path and evidence origin. An empty result must abstain with diagnostics. Synthetic
  summaries are labelled and never outrank original evidence.
- `ContextBuilder` consumes a strict `ContextBudget` and `ContextExpansionPolicy`;
  `deduplicate_segments` removes overlapping parent/child spans. v1-01 ships interfaces
  and pure validation only.
- `AdaptiveRetrievalPolicy` defines `L0_DIRECT`, `L1_STRUCTURAL`, optional
  `L2_REASONING` and `L3_DEEP` with bounded one-step escalation. L0/L1 never require a
  generative model; L2/L3 require explicit opt-in and cannot bypass budgets or
  authorization.
- `DocumentParser` and retrieval are separate interfaces. PageIndex is an optional
  hierarchical retrieval adapter, not a required PDF parser; QMD-like FOSS search
  modules are optional `RetrievalProvider` implementations.

Downstream ownership: `v1-02` builds the Markdown AST and structural tree, `v1-03` the
cross-note graph and provenance, `v1-04` HHKR retrieval/context implementation, `v1-05`
compiler, `v1-06` write safety, `v1-07` evaluation and optional providers, `v1-08`
sync/release. See `docs/adr/0006-hierarchical-retrieval-contracts.md`.

## Canonical knowledge graph and provenance

v1-03 adds a canonical note/claim/relation model with separate UUIDv4 namespaces,
hash-bound source/note evidence, review decisions and temporal context. Portable
schema-v2 JSON lives under `.knowledge/`; notes, aliases and ordered knowledge trails
remain ordinary Markdown. Confirmed adjacency contains only accepted relations with valid
evidence and matching decision bindings. Unreviewed/inferred records are candidates;
rejected, stale or conflicted records are history or quarantine.

`KnowledgeReadSession` pins one vault root descriptor for two observations, payload reads
and explicit excerpts. `load_knowledge_snapshot` validates identity, evidence, decisions,
trails, links, supersession and temporal overlaps, then releases the read model.
`InMemoryKnowledgeGraph` is a bounded, read-only BFS graph with `found`, `no_path`,
`budget_exhausted` and `incomplete_snapshot` outcomes. It has no filesystem, network or
write capability and no SQLite dependency. The storage-neutral node/edge row contract is
documented for a future qualified index owned by v1-06. See `docs/knowledge-model.md`
and `docs/adr/0008-portable-knowledge-graph.md`.

## Hybrid retrieval (v1-04)

`application/retrieval_snapshot.py` freezes a retrieval view from the already validated
snapshot: canonical note bytes, v1-02 trees, observed asset hashes, evidence checks and
confirmed graph input. `adapters/retrieval_fts.py` holds a rebuildable SQLite FTS5 index
under XDG data, keyed by vault fingerprint, with exclusive/shared `flock`, generation
metadata, per-note fingerprints and atomic sibling rebuilds. `application/retrieval_queries.py`
performs deterministic feed fusion, re-grounds every row against note bytes/tree and
exposes L0/L1 only; `application/context_builder.py` renders cited context under a strict
whole-buffer budget. `adapters/vector_store.py` and `local_embeddings.py` implement the
optional dense contract with fake/absent-provider fallback; no weights ship.

The retrieval subsystem receives no vault writer, review gateway or network client. v1-04
owns retrieval-specific index schema, generation publication and rebuild lifecycle; v1-06
owns canonical application. See `docs/retrieval.md` and ADR 0009 (SQLite/FTS5
public-domain admission).

## Compilation drafts

`domain/compilation.py` and `domain/compilation_codec.py` define frozen subjects,
typed decisions, output pieces, lineage rows, coverage counters and the versioned draft
envelope. `application/compiler_snapshot.py` binds exact bytes, hashes, revision, checkout
and policy; `compiler_retrieval.py` queries v1-04 L0/L1 with bounded context;
`compiler_decisions.py` is the pure CREATE/ENRICH/LINK/RECONCILE/SKIP engine;
`compiler_inference.py` prepares explicitly consented inert suggestions;
`compiler_render.py` copies source slices and generated framing separately;
`compiler_lineage.py` verifies exact destinations; `compiler_draft.py` publishes
versioned local envelopes and verifies report/blob bindings on load.
`adapters/llm_http.py` is the optional stdlib HTTP edge with an injected transport.

The compiler receives only read/analysis providers and a local derived store. It cannot
obtain `ApprovalGateway`, `ApplyPermit`, `ChangeApplier` or a canonical write handle.
Canonical application, approval and recovery remain v1-06. See `docs/compiler.md` and
`docs/v1-05-v1-06-handoff.md`.

## Architectural decisions

See `docs/adr/` for the records:

- `0001-cli-and-layers.md` — CLI-first edge, inward dependency direction.
- `0002-vault-identity-and-storage.md` — UUIDv4 notes, XDG runtime, Git ownership.
- `0003-approval-and-recovery.md` — staged ChangeSets, sole writer, recovery.
- `0004-provider-and-network-boundaries.md` — provider seams, no network by default.
- `0005-dependency-admission.md` — FOSS/license gate and provenance.
- `0006-hierarchical-retrieval-contracts.md` — note versus structural identity,
  document hierarchy, derived indexes, grounded retrieval, context budgets and
  adaptive escalation.
- `0007-vault-inventory-and-markdown-ir.md` — loss-aware Markdown IR, derived trees,
  identity drafts and read-only ingestion.
- `0008-portable-knowledge-graph.md` — portable typed records, hash-bound evidence,
  bounded in-memory graph and provenance trust boundaries.
- `0009-sqlite-fts5-admission.md` — official public-domain SQLite/FTS5 admission,
  runtime capability and non-adopted extensions.

## Review and apply ownership (v1-06)

`application/proposal_intake` projects compiler/identity/operator data into
`domain/reviewed_changes`; `proposal_validation` rechecks live bytes, UUIDs, coverage,
attachments and Git; `proposal_review` renders deterministic diffs and subsets;
`review_workflow` owns lifecycle transitions; `adapters/terminal_review` provides the
controlling-TTY challenge; `adapters/review_state` stores intent/audit under XDG state.
Only `adapters/change_applier` (with `adapters/apply_journal` and
`runtime/transaction_fs`/`vault_coordination`) may write canonical files. Retrieval,
compiler, graph, cache and index code never receive a writer or permit.

## Foundation limits

- Proposal manifest limits: 1,000 operations, 10,000 evidence mappings, 1 MiB
  serialized manifest. Larger work must be split into reviewable batches.
- `doctor` performs one bounded config read plus path metadata checks; it never scans
  notes, opens a socket or imports SQLite.
- A normal-user process cannot defend against same-UID malicious Python, a compromised
  kernel or deliberate vault edits. Those are documented residual risks.
