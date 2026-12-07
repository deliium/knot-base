# ADR 0007 — Vault Inventory, Markdown IR and Identity Drafts

Status: Accepted for v1-02 (2026-12-07).

## Context

v1-01 shipped typed `NoteId`, `SourceSpan`, `DocumentTree`, `IndexFingerprint`, guarded
reads and approval boundaries. v1-02 must read an existing Obsidian vault, parse rich
Markdown without rewriting it, and produce reviewable identity findings without applying
canonical writes.

## Decisions

- **Stdlib-only Obsidian IR.** A bounded hand-written scanner parses frontmatter, blocks
  and inline references. No YAML, Markdown or HTML runtime dependency is admitted.
- **Bounded YAML subset.** Frontmatter parsing classifies common scalars, sequences,
  mappings and block scalars. Anchors, aliases, tags and merge keys make the frontmatter
  `unparseable`; raw bytes and spans are preserved. Only lowercase `id` is identity.
- **Raw bytes are authoritative.** Every block, heading, anchor and inline reference has
  a half-open UTF-8 byte span. Coverage regions partition the document exactly.
- **Heading-derived `DocumentTree`.** Sections come from ATX/setext headings; blocks stay
  blocks. No heading becomes a canonical note. Zero-byte notes produce no tree.
- **Locator-based incremental matching.** Derived node ids may change after edits.
  `NodeLocator` matches equivalent content; fewer than 70% unambiguous matches or a
  changed heading skeleton forces a full rebuild with a reason.
- **Manifest/tree separation.** `DocumentTree` carries no asset hashes in v1-02; the
  versioned manifest carries sorted `AssetHash` values so an image edit invalidates the
  owner manifest without rebuilding unrelated trees.
- **Derived-only XDG storage.** Exactly one adapter,
  `knot_base.adapters.derived_store`, writes JSON/bytes, atomically and only under XDG
  cache/data. It never receives a vault root, `ChangeSet`, `ApplyPermit` or approval
  capability. Structural artifacts live under
  `XDG_CACHE_HOME/knot-base/structural/...`.
- **Path-based link resolution.** Links resolve against the inventory with exact,
  relative and shortest-path rules. Duplicate basenames are ambiguous, never silently
  chosen. No target is opened or fetched.
- **Inert identity drafts.** Missing, invalid and duplicate IDs produce findings and
  UUIDv4 drafts under XDG data with `no_apply: true`. Malformed frontmatter is reported
  without a draft.
- **Content-addressed source staging.** Markdown/HTML/text import preserves the original
  bytes and produces explicit input coverage. PDF/DOCX remains `UNAVAILABLE` behind a
  separate license/fidelity gate.
- **Read-only Git probes.** Git is observed with fixed read-only verbs,
  `GIT_OPTIONAL_LOCKS=0` and a sanitized environment. A changed HEAD between probes is
  `STALE_REVISION`.
- **Apply ownership.** v1-05 owns reviewed application. v1-02 never creates a
  `ChangeSet`, never applies a draft and never writes the vault.

## Rejected alternatives

- Requiring PyYAML or markdown-it-py: adds dependency/license surface before the gate.
- A second AST or structural tree: would compete with v1-01 `DocumentTree`.
- Normalizing Markdown during parse: destroys evidence and round-trip fidelity.
- Storing indices or manifests in the vault or Git: violates rebuildable-state ownership.
- Treating basenames as unique: Obsidian permits duplicates.
- Auto-fixing UUIDs: violates reviewed migration.
- A SaaS or proprietary PDF parser: violates the OSI-only policy.
- Using Git reset/clean for cache recovery: destroys user state.

## Consequences

- v1-03 owns typed cross-note graph/provenance and the broader source pipeline.
- v1-04 owns retrieval/chunking over `DocumentTree` and manifests.
- v1-05 owns reviewed application of UUID drafts and other ChangeSets.
- SQLite/FTS5, embeddings, LLM and network providers remain out of v1-02.
