# Retrieval — vectorless-first hybrid search

Knot Base v1-04 implements an offline, inspectable structural + lexical baseline over the
canonical vault, with optional approved-graph expansion, strict context budgeting and a
candidate-only seam for external rankers. Semantic embeddings are optional, never shipped
or downloaded automatically, and currently **NOT TESTED** as a real local runtime.

## Commands

```bash
kb index build --vault /abs/vault [--rebuild] [--dense off|local] [--json]
kb search "query" --vault /abs/vault [--level l0|l1|l2|l3] [--limit N]
           [--note UUID] [--path REL] [--source SOURCE_ID] [--heading TEXT]
           [--tag TAG] [--origin UUID] [--graph] [--dense off|local]
           [--dense-variant raw-leaf-v1|heading-leaf-v1]
           [--context-tokens N] [--json]
kb graph path --from ENDPOINT --to ENDPOINT --vault /abs/vault
           [--max-hops N] [--kind TYPE ...] [--direction out|in|both]
           [--as-of UTC_INSTANT] [--json]
```

Defaults: level `l1`, dense `off`, graph `off`, limit 10, context 1,024 estimated tokens
(also 16 KiB / 8,192 characters). `--level l0` returns ranked hits with no expanded
context. A non-default dense variant requires `--dense local` and is rejected first.
`kb graph path` reads the v1-03 confirmed graph directly and needs no lexical index.
Use `--` before a query that starts with a dash; source text is never interpreted as
arguments.

Exit behaviour: a valid no-evidence query returns `status: "abstained"` / `NO_EVIDENCE`
with exit 0; a missing index is `NOT_FOUND` (exit 3) and creates nothing; stale or corrupt
derived state uses the normal error mapping.

## Storage and ownership

- Canonical Markdown, attachments, evidence and `.knowledge/` records remain authoritative
  in Git.
- The SQLite FTS5 index is derived, owner-private state under
  `XDG_DATA_HOME/knot-base/retrieval/<vault-fingerprint>/index.sqlite3`, with a sibling
  `index.lock`. It is never inside the vault and never committed.
- Builds take an exclusive `flock`; readers open `mode=ro` under a shared lock, verify the
  generation inside a read transaction and reject hot journals with
  `RECOVERY_REQUIRED`. Corrupt or schema-obsolete stores are replaced atomically from a
  sibling rebuild.
- No retrieval code receives a vault writer, review gateway or network client.

See ADR 0009 for SQLite/FTS5 admission. `doctor` proves FTS5 with an in-memory probe.

## What gets indexed

One search unit is derived from an existing v1-02 `DocumentTree` node or from a validated
evidence mapping, never from a re-parse:

- note title/aliases/path/kind/tags as a navigation unit anchored on a real heading line;
- section headings (heading line only, not the whole section);
- block leaves (paragraph, table, code, formula, image, diagram, callout, list, quote,
  citation, link, attachment, raw) with exact note bytes, heading breadcrumb and span;
- exact-copy original excerpts only when a `copy` `TransformationMap` has independently
  validated source and note evidence, a structurally validated note anchor and byte-equal
  excerpts. The excerpt is capped at 4 KiB and keeps both note and source coordinates.
  Mapping-only copies without a decision remain mappings, not approvals.

Every row carries note UUID, note hash, structural node id, exact span, heading path,
result type and origin. Rows are re-grounded against the frozen snapshot before a citation
is returned.

## Tokenization and honest limitations

Search channels use NFC + casefold and fold `ё`→`е` in the search copy only; stored bytes
and coordinates are never normalized. A bounded Russian suffix channel removes one of
`ами, ями, ого, ему, ах, ях, ы, и` when at least four letters remain. This catches many
inflections (`архивами` → `архив`) but is **not** a morphology engine: irregular forms and
many declensions will miss. Exact symbols (`C++`, `FooBar::read_value`, UUIDs, filenames)
travel through a separate ASCII surface channel so punctuation is not lost. Terms are
NFC/casefolded before indexing and querying.

## Fusion, graph and context

- Feeds: identity, lexical (BM25 weights `8,6,4,2,5,1,3`), surface, heading-restricted
  structural and low-weight Russian suffix. Explicit UUID/path/tag/heading/source and
  wikilink-`--origin` filters are hard constraints, not score bonuses. `--origin` restricts
  results to note targets of the origin note's resolved outgoing wikilinks.
- Fusion is deterministic reciprocal rank fusion `sum(1/(60+rank))` using exact rational
  accumulation; the suffix contribution is half weight and only when the unit was absent
  from normal lexical/surface feeds. Ties sort by note UUID, span and node id.
- Graph expansion uses confirmed relations only: 5 seeds, out direction, 2 hops, 24
  adjacency entries per vertex, 100 scanned edges, 32 visited nodes, at most 8 fragments.
  `contradicts`/`supersedes` are annotated, never counted as support. Cutoffs produce
  `GRAPH_EDGE_BUDGET`/`GRAPH_NODE_BUDGET`/`GRAPH_DEGREE_BUDGET` diagnostics; a genuine
  no-path is distinct.
- Context keeps the focal snippet first, adds at most three ancestor **heading lines**
  (never a full enclosing section), deduplicates overlapping note spans, skips opaque
  blocks that do not fit and measures the entire prospective rendered buffer for every
  admission. Graph evidence gets a separate quarter budget. Zero/too-small budgets abstain
  from context without erasing ranked hits.

## Adaptive levels

`L0_DIRECT` and `L1_STRUCTURAL` are always available without a model. `L2_REASONING` and
`L3_DEEP` requests downgrade with `LEVEL_UNAVAILABLE`; no generative call is made. An
explicit graph request at L0 yields `GRAPH_LEVEL_UNAVAILABLE`. No context composer,
reranker or GraphRAG community clustering is part of this slice.

## Optional dense retrieval

The typed capability, manifests, vector validation and fallback are implemented and
tested with fakes. A real local profile (`intfloat/multilingual-e5-small`, ONNX CPU,
384 dimensions, mean pooling, L2 normalization, `query:`/`passage:` prefixes) requires an
operator-provisioned model directory plus a qualified native runtime. Neither ships here,
so `--dense local` currently returns normal vectorless results with
`SEMANTIC_UNAVAILABLE`. Dense-only suggestions are returned in a separate `exploratory`
array with `method: semantic`, never in ranked evidence hits, and never become citations or
confirmed relations. Qualification status is recorded in
[`retrieval-adapter-qualification.md`](retrieval-adapter-qualification.md).

## Measured benchmark (these fixtures only)

`tools/benchmark_retrieval.py --strategies lexical,l1,l1-graph --json` over
`tests/fixtures/retrieval-judgments.json` (13 cases, two synthetic vaults; one warmup and
five measured repetitions per query, 65 samples per strategy):

| Strategy | Recall@1 | Recall@5 | Recall@10 | MRR@10 | False evidence | Mean context tokens | Median / p95 ms |
|---|---|---|---|---|---|---|---|
| lexical only | 0.773 | 0.864 | 0.864 | 0.864 | 0.0 | 0 | 0.61 / 0.81 |
| L1 lexical+structural | 0.773 | 0.864 | 0.864 | 0.836 | 0.0 | 95.7 | 0.77 / 0.96 |
| L1 + approved graph | 0.773 | 0.864 | 0.909 | 0.836 | 0.0 | 105.2 | 0.83 / 1.31 |

The same run reports an index size of 118,784 bytes, peak RSS of about 30 MiB, zero
generative calls, zero local embedding calls and zero duplicate hits. `l1-graph` reports
`graph` among its active feeds; `l1` reports `structural`. These figures are machine- and
corpus-specific; they are measurements, not targets.

These numbers describe a tiny synthetic corpus. Graph expansion added one target at a rank
below 1 in the dedicated graph-expansion case, improving Recall@10 from 0.864 to 0.909
while MRR@10 stayed at 0.836; structural text alone did not change Recall@1. That is not a
general improvement claim for hierarchy or graph expansion. Dense variants remain
`NOT TESTED`. No invented scores are reported.

## Incremental refresh and recovery

Per-note fingerprints (`note_id`, note hash, units digest, unit count) reuse unchanged
notes and replace changed/removed ones. Moves update path postings; a metadata-only or
rename update does not invalidate unrelated units. Deleted notes are removed, and replacing
a referenced asset advances the revision/generation. A changed embedding input key
invalidates only the affected vectors once a qualified dense build exists. File mtimes and
Git diffs alone are never treated as equality. Builds revalidate the pinned source
observation immediately before publication; concurrent changes yield `STALE_REVISION`.
Readers refuse a hot journal with `RECOVERY_REQUIRED`; only an explicit build reconciles or
replaces the store and clears stale journal sidecars.

## Security boundaries

- Search results are inert data. No snippet can select a tool, path, permission or
  approval decision.
- Logs remain allowlisted and redacted: no query text, snippets, paths, SQL, absolute
  locations or model content on stderr. `--json` output is an explicit result projection.
- The index adapter never receives a vault root; it is bound to an XDG data path.
- Retrieved excerpts never execute embedded HTML, code or formulas.

## Related

- [`knowledge-model.md`](knowledge-model.md) — canonical notes, claims, relations and
  provenance.
- [`v1-03-v1-04-handoff.md`](v1-03-v1-04-handoff.md) — predecessor verification.
- [`adr/0009-sqlite-fts5-admission.md`](adr/0009-sqlite-fts5-admission.md) — SQLite policy.
