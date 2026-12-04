# Portable `.knowledge/` metadata

This directory holds approved, portable knowledge metadata:

- `policy.json` — the approved preservation policy (schema versioned).
- `decisions/` — human-approved decisions.
- `relations/` — approved relations between notes.
- `sources/` — portable source manifests with digests and locators.
- `originals/sha256/` — immutable original bytes retained by content hash.

Everything here is human-readable, Git-synced and schema-versioned. It contains no
secrets, machine paths, approval tokens, SQLite databases, locks, queues, logs or live
runtime state. Local caches and rebuildable indices live under XDG directories instead.

Canonical notes and attachments remain the primary authority. If an original is kept
outside the vault, its manifest records a non-secret reference plus digest; a missing
material warning appears on another device. Approval is always a human decision made
through the application, never a value committed here.
