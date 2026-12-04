# ADR 0002 — Vault identity, XDG runtime and Git ownership

- Status: Accepted
- Date: 2026-12-04

## Context

Notes are renamed, moved and edited across devices. Filenames are not identity. Local
caches must not be confused with canonical content, and a checkout path is not a
device or approval identity.

## Decision

- Every canonical note has a UUIDv4 in YAML property `id`, canonical lowercase
  hyphenated. UUIDs are stable across rename, restructuring and devices. New notes get
  a new UUIDv4 from an injected ID factory.
- `NoteId`, `SourceId`, `ChunkId`, `ProposalId`, `BlobKey`, `JobId`, `CacheKey` and
  `Revision` are disjoint types. Source and chunk identifiers use separate namespaces
  and are never used as note storage keys.
- Legacy missing, non-UUID or duplicate IDs are findings. They are never rewritten
  automatically; a reviewed migration ChangeSet records old/new identity.
- A local `VaultFingerprint` is SHA-256 over
  `b"knot-base:local-vault:v1\0" + os.fsencode(canonical_root)`. It scopes disposable
  local state only. It is never written into the vault and never constitutes approval.
- Canonical notes, attachments and approved portable `.knowledge/` metadata live in
  the Git vault. SQLite/graph/vector indices, caches, staged input, queues, models and
  logs live under XDG base directories and are rebuildable.
- An optional private Git repository for immutable content-addressed results is a
  future `CacheStore` backend behind an interface, never a hard dependency and never
  the source of truth.

## Rejected alternatives

- **Filename/path-derived IDs.** Break on rename and collide across devices.
- **A single global runtime directory.** Blends checkouts and can leak state between
  vaults; no per-vault isolation.
- **Git-syncing a live SQLite database or lock.** Mutable local runtime state must not
  be committed.
- **Storing device paths or fingerprints in notes.** Leaks local topology and confuses
  content identity.

## Consequences

- Moving a checkout creates a new disposable namespace; that is expected.
- Changed bytes at the same root keep the same fingerprint; caches must independently
  verify the canonical revision.
- Approval binds to the live root device/inode as well as the fingerprint.

## Evidence

`domain/identity.py`, `runtime/paths.py`, `tests/unit/test_identity.py`,
`tests/unit/test_runtime.py`, `tests/integration/test_git_fixture.py`.
