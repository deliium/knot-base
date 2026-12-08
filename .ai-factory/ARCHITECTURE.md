# Knot Base — Architecture Summary

Full rationale lives in `docs/architecture.md`, `docs/adr/` and
`docs/threat-model.md`.

## Layers and dependency direction

```text
cli / bootstrap (edges)
        |
application (use cases)
        |
ports (Protocols)
        |
domain (stdlib-only frozen values)

runtime/* = Linux XDG, safe reads, settings, doctor (edge utilities)
```

- `domain` imports only stdlib and `knot_base.domain`.
- `ports` imports `domain`.
- `application` imports `domain` and `ports`.
- Concrete adapters import inward; they never receive a vault root write handle.
- `bootstrap.py` is the only composition root. It builds separate frozen bundles for
  read/analysis, review and apply. Read/analysis gets neither gateway nor applier;
  review gets only the review gateway; apply gets only verifier + applier.

## Canonical write boundary

Analysis/indexing may run automatically. Durable writes are immutable typed
`ChangeSet`s (`Create`, `Replace`, `Move`, `Archive`, `PublishMetadata`) with evidence
mappings and issues. A human reviews the exact digest, scope and checkout binding; an
in-process single-use `ApplyPermit` is verified against the live root device/inode. The
sole `ChangeApplier` validates preconditions, journals and writes. v1-06 implements the
production writer/recovery engine; the foundation ships contracts, fakes and an AST
boundary test only.

## Data ownership

Canonical: vault Markdown, attachments, `.knowledge/` approved policy/decisions/
relations/source mappings/originals. Local and rebuildable: XDG indices, caches, staged
input, proposals, queues, logs, locks, models. Canonical vault wins if local state lags.

## Enforced boundaries

- `tests/architecture/test_write_boundary.py` checks import direction, writer
  capability holders, raw filesystem writes, dynamic imports and permit minting.
- `tests/architecture/test_port_typing.py` proves disjoint identity types.
- `tests/architecture/test_retrieval_boundaries.py` proves parser/retrieval/provider
  interfaces cannot reach the canonical writer and that optional HHKR components are
  absent by default.
- `tests/unit/test_safe_read.py` covers traversal, symlinks, hard links, special files,
  swaps, size limits and procfs failure.
- `docs/threat-model.md` maps T1–T14 threats to tests/owners.

## v1-02 vault ingestion

Adapters live in `src/knot_base/adapters` and import inward only. Exactly one adapter,
`derived_store`, writes, atomically and only under XDG cache/data; it cannot receive a
vault root, ChangeSet or approval capability. `kb vault inspect|parse|structure|ids` and
`kb source import` are read-only with respect to the vault. v1-02 owns inventory, the
loss-aware Markdown IR, `DocumentTree` construction, structural manifests, path-based
link/asset reports and inert UUID drafts. v1-03 owns the graph/provenance pipeline;
v1-05 owns draft-only knowledge compilation and v1-06 owns reviewed application.

## Retrieval foundation

Canonical note UUIDs (`NoteId`) and derived `StructuralNodeId` values are separate
namespaces; index identifiers are never written into Markdown. `DocumentTree` preserves
the note's internal hierarchy and UTF-8/CRLF-aware source spans, while the cross-note
knowledge graph remains a distinct domain. `StructuralIndex`, `LexicalIndex`,
`SemanticIndex` and `GraphIndex` are derived and invalidated by `IndexFingerprint`
(schema/index/parser versions, note bytes, asset hashes, embedding metadata).
`RetrievalCandidate`/`RetrievalResult` require grounded note/node/span citations and
explicit abstention; `ContextBudget` and `ContextExpansionPolicy` bound context work.
`AdaptiveRetrievalPolicy` keeps L0/L1 LLM-free and gates optional L2/L3. Production
parsing/tree building belongs to v1-02, graph extraction to v1-03 and HHKR retrieval to
v1-04. See `docs/adr/0006-hierarchical-retrieval-contracts.md`.

## v1-03 canonical knowledge and provenance

`src/knot_base/domain/knowledge.py`, `provenance.py`, `knowledge_codec.py` and
`knowledge_graph.py` define notes, claims, typed relations, evidence anchors, decisions,
temporal context and bounded graph contracts. `application/knowledge_snapshot.py`
validates a coherent read model; `adapters/knowledge_reader.py` pins one vault root;
`adapters/knowledge_graph.py` is a read-only in-memory BFS graph with bounded expansion.
`application/knowledge_queries.py` resolves entities, inspects inert candidates and
re-reads explicit excerpts. `kb knowledge ...` composes only read capabilities and never
receives a writer, review gateway or network provider. SQLite/FTS5 admission is recorded
in ADR 0009; v1-04 owns the retrieval index lifecycle. See `docs/knowledge-model.md` and
`docs/adr/0008-portable-knowledge-graph.md`.

## v1-04 hybrid retrieval

`application/retrieval_snapshot.py` freezes a retrieval view over verified note bytes,
v1-02 trees, evidence checks and asset hashes. `domain/retrieval_index.py` and
`domain/search_tokens.py` define storage-neutral units, options and deterministic
tokenization. `adapters/retrieval_fts.py` owns the rebuildable SQLite FTS5 index under XDG
data (ADR 0009) with generation publication, `flock` and atomic rebuilds.
`application/retrieval_queries.py` fuses identity/lexical/surface/structural/suffix feeds,
optionally expands confirmed graph neighbours and returns grounded L0/L1 citations.
`application/context_builder.py` renders strictly budgeted context.
`adapters/vector_store.py` and `local_embeddings.py` implement the optional dense
contract; no weights ship and `--dense local` reports `SEMANTIC_UNAVAILABLE` by default.
Retrieval receives no vault writer, review gateway or network client.

## v1-05 knowledge compilation

`domain/compilation.py` and `domain/compilation_codec.py` define frozen subjects, typed
CREATE/ENRICH/LINK/RECONCILE/SKIP decisions, output pieces, lineage rows, coverage
counters and the versioned draft envelope. `application/compiler_snapshot.py` binds exact
bytes, hashes, revision, checkout and policy; `compiler_retrieval.py` uses v1-04 L0/L1
with bounded context; `compiler_decisions.py` is the pure decision engine;
`compiler_inference.py` prepares explicitly consented inert suggestions;
`compiler_render.py` copies source slices and generated framing separately;
`compiler_lineage.py` verifies exact destinations and footnote context;
`compiler_draft.py` publishes versioned local envelopes and verifies report/blob bindings
on load. `adapters/llm_http.py` is the optional stdlib HTTP edge with a killable transport
child.

The compiler receives only read/analysis providers and a local derived store. It cannot
obtain `ApprovalGateway`, `ApplyPermit`, `ChangeApplier` or a canonical write handle.
Canonical application, approval, journaling and recovery remain v1-06. See
`docs/compiler.md` and `docs/v1-05-v1-06-handoff.md`.

## v1-08 CLI, sync and portable cache

`cli.py` adds `init`, alias routes and `index refresh` over existing services; `bootstrap.py`
remains the sole composition root. `application/compiler_materialization.py` publishes
typed `.knowledge/{sources,evidence,transformations,events}/` lineage inside the reviewed
ChangeSet so a fresh-XDG repeat can prove and reuse a prior materialization. The
retrieval adapter copies the live SQLite database to an owned scratch sibling, applies
only changed note groups, checks caps/FTS/revalidation and publishes with a no-replace
rename. `runtime/git_state.py:observe_sync` is read-only and `application/sync_verify.py`
projects local convergence. `domain/portable_cache.py` and
`adapters/portable_cache.py` implement the optional immutable object cache; publication
is a no-replace staged directory under an explicitly configured private Git checkout.
Typed reads validate the full input manifest before returning a payload; search may use a
valid hit only for advisory source-block coverage and falls back to local computation on
misses or corruption. The cache receives no writer, approval or permit capability. Release
qualification is bound by `tools/release_evidence.py`, which checks source-archive, wheel,
installed-package, SPDX, corpus, evaluation-receipt and per-host evidence before readiness
is true. See `docs/cli-and-sync.md`, `docs/obsidian-integration.md` and
`docs/release-readiness.md`.

## v1-07 evaluation harness

`domain/evaluation.py` and `domain/eval_receipt.py` define immutable corpus, judgment,
trace, compiler-observation, safety-observation and run-receipt records. The corpus
adapter verifies admitted bytes and keeps public/input projections separate from sealed
labels; the evaluation runner uses only read/analysis retrieval seams. `application/
eval_metrics.py` scores note and span ranking, served coverage, redundancy, answer
outcomes and cost; `application/eval_compiler.py` scores exact compiler retention;
`application/eval_safety.py` aggregates disposable refusal/recovery observations.
`application/evaluation.py` assembles receipts; `bootstrap.py` remains the sole
composition root for native arm runs and receipt publication. Runs publish a
source-text-free trace projection and the judgment projection beside the receipt, bind
their hashes in the receipt and revalidate the bundle after execution. `baseline`,
`hhkr` and `compiler` suites are distinct; only `native-baseline` is an admitted profile.
The read-only compiler arm is an identity retention control, while real staged compiler
and disposable review/apply gates remain test-qualified. The `kb eval` edge can read and
compare completed XDG runs but never receives a vault writer, approval gateway or network
provider. Optional dense/tree/graph candidates remain `NOT TESTED` until separately
admitted.
