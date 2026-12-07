# v1-05 → v1-06 handoff: draft integrity and approval boundary

v1-05 publishes immutable local compilation drafts. v1-06 owns human review, approval,
last-moment precondition checks, canonical mutation, journaling, recovery and any
`.knowledge/` publication. No route in v1-05 can write canonical content.

## What v1-06 receives

`kb compile show --proposal <id> --version <n>` loads a `DraftEnvelope` only after:

- the verified head pointer names that version and digest;
- the envelope version digest equals `changeset_digest(change)`;
- the coverage report hash equals `envelope.report_hash` and its `snapshot_key` equals
  `envelope.snapshot_hash`;
- every operation blob exists with its declared size and SHA-256;
- exact retained/relocated destinations are projected into `change.evidence_mappings`;
- the checkout fingerprint/device/inode, base revision and Git HEAD are bound.

The richer coverage, link/asset manifest, decision rationale and retention bindings are
hash-bound through the `COMPILER_REVIEW_MANIFEST` info issue. The review manifest digest
is not a policy digest and does not replace the ChangeSet digest.

## Required review content

A human must review at least:

- the exact ChangeSet digest, checkout binding, base revision and policy digest;
- every operation target, artifact kind and note UUID;
- the complete coverage report, including `verified_bytes`, `needs_review` and
  `blocked` states and every warning/omission;
- link migrations, especially each enumerated pending inbound site after an archive;
- affected assets and opaque attachments whose bytes are verified but whose meaning is
  not;
- generated signposts, frontmatter and enrichment provenance markers.

`needs_review` may be acceptable to a human; `blocked` must never be offered an apply
path.

## Preconditions v1-06 must recheck

Immediately before mutation, re-observe the live vault and confirm:

- the same checkout device/inode/fingerprint and Git HEAD;
- the same base revision and inventory rules/policy digest;
- expected hashes and UUIDs for every `Replace`, `Archive` and `Move`;
- target absence for every `Create`;
- content-addressed originals are present and byte-identical (create when absent, never
  overwrite differing bytes);
- no path traversal, symlink escape, case-fold collision or destination conflict;
- the exact staged blob bytes still match the envelope.

Any mismatch is `STALE_REVISION` or `DESTINATION_CONFLICT`; do not silently re-plan.

## Local gates run

- `python -m pytest -q`: 685 passed, 2 release-only skipped.
- Ruff lint/format and strict mypy: passed (87 source files).
- `ci/check-v1-02.sh`, `ci/check-v1-03.sh`, `ci/check-v1-04.sh`: OK.
- `PATH="$PWD/.venv/bin:$PATH" bash ci/check-v1-05.sh`: `v1-05 offline demonstration: OK`.
- `kb doctor --json`: FTS5 `ok` on the local baseline.

Qualified wheelhouse, network-isolated installed-CI and optional runtime/model
qualification are **not run** here; see `docs/dependencies.md`.

## Explicitly out of scope for v1-05

- approval or permit minting;
- `kb apply`, `kb recover`, journal or backup engine;
- canonical note, attachment or `.knowledge/` writes;
- UUID migration of invalid legacy IDs;
- repository-wide link rewrites beyond explicit migration records;
- roadmap milestone closure or numbering changes.
