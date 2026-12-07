# ADR 0005 — Dependency admission and licensing

- Status: Accepted
- Date: 2026-12-04

## Context

The product promises 100% open-source components. A transitive wheel, a bundled native
library or an apparently permissive package can still introduce a non-OSI or
incompatible obligation. The repository's own `LICENSE` is CC0-1.0, which is a public
dedication but is **not** OSI-approved; that is a first-party release question and not
an exception for third-party dependencies.

## Decision

- Maintain a per-platform flat lock with exact versions and SHA-256 hashes for every
  selected wheel.
- Maintain a licensing ledger with one reviewed record per artifact: normalized name,
  version, role (`runtime`, `build`, `dev`, `platform`), parent/containment, artifact
  hash or distro package identity, source/license URLs, declared and concluded SPDX
  expressions, OSI evidence, maintenance evidence, compatibility rationale,
  obligations, reviewer and date.
- `tools/check_dependencies.py` runs two fail-closed gates:
  - `artifacts`: before any install, inspect the local wheel copies as data and verify
    hash, platform, closure and reviewed license terms.
  - `installed`: after install, compare installed distribution metadata and native
    links against the approved records and emit a deterministic SPDX 2.3 SBOM.
- `NOASSERTION`, missing metadata, `LicenseRef-*`, unreviewed exceptions, non-OSI code
  and source/binary discrepancies block admission.
- `AND` requires every term; `OR` requires one reviewed chosen term; `WITH` exceptions
  are reviewed explicitly.
- SQLite/FTS5 admission was re-decided by the owner on 2026-12-08: official public-domain
  SQLite is permitted under the revised "OSI-approved or verified public-domain" rule.
  See ADR 0009. FTS5-dependent retrieval work is no longer blocked; no proprietary SQLite
  extension is admitted, and additional tokenizers/models still require their own review.
- Coverage.py is excluded because its measurement store uses SQLite. SlipCover is the
  selected coverage tool (Apache-2.0).
- No dependency is adopted by this plan beyond the build/test toolchain; runtime
  project dependencies are empty.

## Rejected alternatives

- **Trusting `pip list` or PyPI metadata alone.** Misses bundled code, transitive
  artifacts and installed drift.
- **Allowing unknown licenses "temporarily".** Silently becomes a release blocker.
- **Vendoring SQLite to dodge the policy.** The license conflict remains.

## Consequences

- Toolchain upgrades require fresh lock/ledger evidence.
- The foundation builds a wheelhouse from an approved set and runs offline.
- Public product release remains gated on resolving first-party CC0-1.0/OSI claims.

## Evidence

`requirements/`, `tools/check_dependencies.py`, `tools/bootstrap-offline.sh`,
`tests/unit/test_dependency_gate.py`, `docs/dependencies.md`.
