# ADR 0008 — Portable Knowledge Model and Bounded Typed Graph

Status: Accepted for v1-03 (2026-12-07).

## Context

v1-01 defined canonical note identity, structural contracts, retrieval boundaries and
approval gates. v1-02 implemented read-only inventory, loss-aware Markdown IR,
`DocumentTree` manifests and link/asset reporting. The remaining gap was a canonical
model for facts, typed cross-note relations and provenance that stays readable in
Obsidian and does not require a graph database.

## Decisions

- **Markdown remains authoritative.** Notes use YAML UUIDv4 `id`, `kb_schema: 2`,
  `type`, `title` and optional `aliases`. Aliases and knowledge trails are Markdown
  projections, never separate JSON identity.
- **One JSON envelope per record.** `.knowledge/` stores sources, evidence, claims,
  relations, decisions, transformations, events and one policy. Encoding is sorted,
  two-space JSON with LF and explicit nulls. No YAML/JSON library is added; stdlib JSON
  and the existing bounded frontmatter scanner are used.
- **Separate axes.** Relation kind, relation status (`explicit|inferred|verified|rejected`),
  epistemic status, publication state and claim origin are independent values. None is an
  approval capability.
- **Evidence is hash-bound, not text-bound.** Source and note anchors bind a snapshot
  digest, exact byte span, excerpt digest and optional structural coordinates. Rename does
  not weaken validation; changed bytes or structure become explicitly `stale`. Archived
  exact evidence remains inspectable as `historical`.
- **Decisions bind content.** Decision digests cover the subject and evidence; relation
  decisions also cover each claim endpoint's binding digest. A material edit under the
  same UUID invalidates prior verification. Decisions are provenance, not authentication.
- **Confirmed adjacency is narrow.** Only accepted relations with valid evidence,
  matching decisions/bindings and resolvable endpoints enter confirmed traversal.
  Inferred/unreviewed relations are candidates; rejected or stale relations are history.
  Supersession cycles are invalid; ordinary cycles are allowed.
- **Bounded read-only graph.** `InMemoryKnowledgeGraph` is rebuilt from the validated
  snapshot, has no filesystem/network/write capability, and enforces depth, node and edge
  caps. Path explanation is deterministic BFS; `no_path`, `budget_exhausted` and
  `incomplete_snapshot` are explicit.
- **Portable interchange.** `export` emits an envelope of note/companion digests and exact
  record text; `check-import` validates wire metadata against real bytes and never writes.
  Conflicts and unknown legacy shapes are refused, not repaired.
- **Legacy is read-only.** v1 records are decoded by directory/shape into views with a
  migration preview and retained originals. They cannot acquire verification.
- **No SQL requirement.** A storage-neutral node/edge/edge-evidence row contract is
  documented for future qualified storage. SQLite/FTS5 was later admitted by ADR 0009;
  v1-04 owns the retrieval index lifecycle.

## Consequences

- Users can inspect readable Markdown and portable JSON without Knot Base.
- Rebuilding from a clone preserves note identity, confirmed edges, temporal context and
  evidence; derived similarity never becomes an approved relation by accident.
- The graph is intentionally small and stateless. Large-vault performance belongs to a
  future qualified index, not this milestone.
- Human review remains the authority for semantic preservation and every canonical write;
  these types do not grant write access.
