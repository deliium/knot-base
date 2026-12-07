# ADR 0009 — SQLite/FTS5 admission

- Status: Accepted (owner decision)
- Date: 2026-12-08
- Supersedes the SQLite/FTS5 prohibition in ADR 0005

## Context

ADR 0005 required OSI-approved licences and treated upstream SQLite's public-domain
dedication as incompatible with that rule, blocking FTS5-dependent retrieval. The owner
reviewed the dependency policy for the v1-04 hybrid retrieval plan and narrowed the
conflict.

## Decision

- The dependency rule is: **OSI-approved open-source software or independently verified
  public-domain software** is permitted. Proprietary, source-available-only,
  non-commercial and closed-source dependencies remain prohibited.
- Official SQLite and its bundled FTS5 implementation, distributed with CPython's
  standard-library `sqlite3` on Linux, are admitted as public-domain software.
- The admission covers the official implementation only. No proprietary SQLite extension,
  hosted database, SDK or unqualified tokenizer is admitted by this decision.
- `doctor` performs an in-memory `CREATE VIRTUAL TABLE ... USING fts5` probe and reports
  `fts5: ok` or `failed/UNAVAILABLE`. A missing FTS5 runtime is an actionable environment
  error, not a silent fallback to a different backend.
- Python's `sqlite3` is standard library; no package is added to the dependency closure.
  Additional tokenizers, morphological analysers, embedding models and native inference
  runtimes must still be audited independently with exact versions and hashes.
- Russian suffix handling remains a documented heuristic, not a morphology claim.

## Evidence

- Official licence: <https://www.sqlite.org/copyright.html>
- FTS5 documentation: <https://www.sqlite.org/fts5.html>
- Source licence file: <https://github.com/sqlite/sqlite/blob/master/LICENSE.md>
- Runtime capability: `src/knot_base/runtime/doctor.py`, `tests/integration/test_doctor.py`
- Storage adapter: `src/knot_base/adapters/retrieval_fts.py`
- Offline capability demo: `ci/check-v1-04.sh`

## Consequences

- `docs/dependencies.md` records SQLite as public domain and removes the previous blocker.
- `ci/check-linux.sh` requires an FTS5-capable qualified interpreter by default
  (`KB_EXPECT_FTS5=1`); it no longer asserts that SQLite is absent.
- Derived indexes stay outside the Git vault and remain rebuildable.
- The first-party CC0-1.0 release question and all non-SQLite optional components remain
  separate decisions.
