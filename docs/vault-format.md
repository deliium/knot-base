# Vault Format and Data Ownership

Knot Base stores knowledge in a **single canonical, Git-synced Markdown vault**. The
vault stays useful without Knot Base: notes are ordinary Obsidian Markdown, attachments
are ordinary files, and approved portable metadata is human-readable JSON.

## What is canonical

| Path | Authority | Content |
|---|---|---|
| `*.md` | Canonical | Notes with YAML properties, `[[wikilinks]]`, tables, embeds, code, formulas, callouts, citations |
| `assets/` and other attachments | Canonical | Images and binary attachments referenced by notes |
| `.knowledge/policy.json` | Canonical (approved) | Preservation policy, schema-versioned |
| `.knowledge/decisions/` | Canonical (approved) | Human-approved decisions |
| `.knowledge/relations/` | Canonical (approved) | Approved note relations |
| `.knowledge/sources/` | Canonical (approved) | Portable source manifests: source namespace id, digest, media type, relative archive reference, locator mapping |
| `.knowledge/originals/sha256/<digest>` | Canonical (approved) | Immutable original bytes retained by content hash |

Every canonical note carries `id: <lowercase UUIDv4>` in YAML. The ID is independent of
filename and path. Source and chunk IDs are separate namespaces and never become a note
storage key. Missing, non-UUID or duplicate IDs are findings for a reviewed migration;
they are never rewritten silently.

## What is not canonical

The following live under XDG directories and are rebuildable or ephemeral. They are
never committed to Git:

- SQLite/graph/vector indices and search caches.
- Structural manifests and parse metadata (`XDG_CACHE_HOME/knot-base/structural/...`).
- Staged, unapproved source bytes and proposal drafts (`XDG_DATA_HOME/knot-base/...`).
- Locks, queues, running jobs and recovery runtime state.
- Logs, audit streams, model caches and downloaded model files.
- Absolute device paths, secrets, tokens and credentials.

Inventory rules: `.git`, `.obsidian`, `.trash`, virtualenvs, caches, build output and
IDE directories are excluded by default. `vault.exclude` adds relative directories;
`vault.include_obsidian` includes `.obsidian` metadata. Symlinks, special files,
multiply-linked files, cross-device files and non-UTF-8 names are reported and never
followed. `.knowledge/` is inventoried as canonical metadata, never parsed as a note.

Frontmatter identity uses only lowercase `id`. The subset parser never resolves YAML
anchors, aliases or tags; unparseable frontmatter is preserved byte-for-byte and reported.
Missing, invalid and duplicate IDs produce findings and inert UUIDv4 drafts under XDG
data (`drafts/identities/...`, `no_apply: true`). They are not applied in v1-02.
Source staging is content-addressed under XDG data; original bytes are never rewritten.

The canonical vault wins whenever local runtime state lags or is lost. Deleting XDG
state may cost time to rebuild, but it never rewrites canonical content.

## Portable `.knowledge/` rules

- Every JSON record has `"schema_version": 1`.
- Paths inside records are relative and must not escape the vault.
- No operational approval tokens, secrets, absolute paths, SQLite files, locks, queues,
  logs, drafts or mutable job state.
- Fixture records use `fixture_status`/`synthetic-approved-example` markers. They are
  not real approvals.
- An original may be retained in the vault (as in the fixture) or referenced externally
  with a non-secret locator plus digest. A missing material warning must appear on
  another device; the canonical note remains readable.
- v1-02/v1-03 validate and render these records against actual input; v1-06 applies
  writes through the approval boundary.

## Schema version 2

v1-03 introduces schema-version-2 records for the canonical knowledge model. A record is
one UTF-8 JSON envelope:

```json
{"schema_version": 2, "record_type": "evidence", "record": {"...": "..."}}
```

| Path | Record | Notes |
|---|---|---|
| `.knowledge/policy.json` | Policy | Both preservation and approval booleans must be true |
| `.knowledge/sources/<source-id>.json` | Source | `source_id_for(content_hash, media_type)`; archive path is content-addressed |
| `.knowledge/evidence/<uuid>.json` | Evidence | Source-byte or note-structure anchor; excerpt digest |
| `.knowledge/claims/<uuid>.json` | Claim | Owning note UUID, evidence ids, publication |
| `.knowledge/relations/<uuid>.json` | Relation | Typed endpoints, status, evidence, temporal, publication |
| `.knowledge/decisions/<uuid>.json` | Decision | Subject/evidence/endpoint digests and review provenance |
| `.knowledge/transformations/<uuid>.json` | TransformationMap | Ordered input/output evidence ids |
| `.knowledge/events/<uuid>.json` | ProvenanceEvent | Immutable observed/imported/transformed/reviewed/superseded record |
| `.knowledge/originals/sha256/<digest>` | Original bytes | Canonical, immutable |

Canonical notes remain the authority for note content, aliases and trails. Schema-version-1
records are decoded as read-only legacy views with a migration preview; they are never
upgraded or rewritten by a read command. Two devices reading identical v2 records get
identical typed values. Conflicts, duplicate keys/ids, unknown fields, invalid timestamps
and wrong scalar types are refused with stable diagnostics. A non-rejected `supersedes`
relation requires `observed_at` and a source claim observed later than its target; both
assertions and their provenance remain stored. Portable export re-verifies record hashes,
is capped at 64 MiB, and validates the final snapshot before writing.

The local SQLite/FTS5 index is not required to survive a clone. `kb knowledge` rebuilds a
bounded in-memory graph and validates portable records on every invocation. See
`docs/knowledge-model.md` and `docs/adr/0008-portable-knowledge-graph.md`.

## Optional private results repository

A second, optional private Git repository may later synchronize **immutable
content-addressed** expensive results (for example, cached embeddings or analyses).
It is a future `CacheStore` backend, never authoritative, never required, and never
used for live SQLite databases, locks, mutable queues, secrets or running jobs.

## Review and transaction state

- Reviewed proposals, approval intent, audit events, transaction journals and staged
  pre/postimages live under `XDG_STATE_HOME/knot-base/review/` and
  `XDG_STATE_HOME/knot-base/transactions/` with owner-private modes. They are never
  Git-synchronized and never replace canonical vault truth.
- `.kb-txn` at the vault root is reserved for the short apply/recovery window. It is
  excluded from KB inventories while active; an unexpected object at that name blocks.
- `DELETE` removes a path from the working knowledge path only after a verified
  `.knowledge/originals/sha256/<hash>` original exists. Removed objects are quarantined,
  not permanently destroyed.

## Git behavior

- The vault is a Git repository. Knot Base never creates branches, worktrees, pull
  requests or automatic pushes.
- `tests/fixtures/vault/.gitattributes` sets `* -text` so the synthetic specimen keeps
  exact bytes (including the CRLF original) in Git.
- `tests/fixtures/vault-manifest.json` records the expected SHA-256 and size of every
  fixture file, including dot files and binary content.
