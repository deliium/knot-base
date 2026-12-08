# Knot Base — Project Description

## Product

Knot Base (`knot-base`, command `kb`) is a local-first, human-guided knowledge compiler
for Obsidian-native Markdown. It preserves evidence and original material while turning
heterogeneous sources and existing rich articles into a coherent personal encyclopedia.

v1 is a functional, safe Linux CLI. v2 puts end-user controls inside Obsidian/plugins
over the same application services. There is no separate visual editor or web app.

## Tech Stack

- **Language/runtime:** Python 3.12+ (CPython), Linux x86_64 baseline.
- **Runtime dependencies:** none beyond the Python standard library.
- **Build:** setuptools + wheel, PEP 517/621, `src/` layout (`src/knot_base`).
- **CLI:** `argparse`; entry point `kb = knot_base.cli:main`.
- **Tests:** pytest, hypothesis (property tests), SlipCover coverage (not coverage.py;
  SQLite is unadopted under the OSI-only policy).
- **Static checks:** Ruff (lint/format), mypy strict.
- **Dependency admission:** `requirements/platforms.json`, flat hash locks and an
  SPDX license ledger; `tools/check_dependencies.py`; offline wheelhouse.
- **Storage:** canonical Obsidian Markdown/YAML vault in Git; XDG local rebuildable
  runtime. Official SQLite/FTS5 is admitted as verified public-domain software (ADR 0009);
  no package is added to the wheel closure.
- **v1-02:** read-only inventory, lossless Obsidian IR, `DocumentTree` manifests, link and
  asset reports, inert UUID drafts, content-addressed source staging and
  Markdown/HTML/text import. PDF/DOCX is `UNAVAILABLE` pending the qualification gate.
- **v1-03:** portable `.knowledge/` notes, claims, evidence anchors, temporal candidates
  and confirmed-only relations; read-only entity resolution and bounded graph queries.
- **v1-04:** revision-bound SQLite FTS5 lexical index, structural/identity feed fusion,
  L0/L1 grounded citations, strict context budgets and an optional dense-contract seam.
- **v1-05:** draft-only knowledge compilation: frozen inputs, resumable decision
  checkpoints, bounded evidence planning, CREATE/ENRICH/LINK/RECONCILE/SKIP decisions,
  byte-preserving rendering, element-level lineage and immutable local draft envelopes.
- **v1-06:** digest/revision-bound review, sole `ChangeApplier`, journaled apply,
  recovery and original retention.
- **v1-07:** sealed synthetic evaluation corpus, isolated native lexical/graph study,
  distinct baseline/hhkr/compiler suites, source-text-free traces, compiler identity and
  byte-fidelity scoring, disposable safety qualification and versioned `kb eval`
  receipts. Optional dense/candidate arms remain `NOT TESTED`.
- **v1-08:** existing-vault `kb init`, stable CLI aliases, origin-aware approval
  bindings, content-addressed compiler materialization lineage and fresh-XDG repeat,
  atomic incremental index refresh, read-only `kb sync verify`, optional immutable
  private Git cache with typed hit/fallback diagnostics and dry-run GC, and installed
  Linux qualification bound by `tools/release_evidence.py`.

## Repository structure

```text
src/knot_base/
  cli.py            argparse edge and output projection
  diagnostics.py    injected clock/id, structured redacted logging
  bootstrap.py      sole composition root (read/review/apply bundles)
  ports.py          provider Protocols
  domain/           results, identity, records, changes, structure, indexes, retrieval,
                    context, knowledge, provenance, compilation (stdlib only)
  application/      use cases (inventory, retrieval, compilation, approval-aware workflow)
  adapters/         Markdown/source parsers, FTS5 index, derived store, knowledge reader,
                    bounded graph and optional stdlib HTTP inference
  runtime/          XDG paths, settings, guarded reads, doctor
tools/              offline dependency/license gate and bootstrap
requirements/       platforms, hashes, license ledger
tests/              unit, property, architecture, integration, fixtures
docs/               vision, architecture, ADRs, threat model, format, development
ci/                 offline Linux runner and systemd templates
```

## Commands

Current: `kb --help`, `kb version`, `kb init`, `kb doctor [--vault ABSOLUTE_PATH] [--json]
[--verbose]`, `kb vault inspect|scan|parse|structure|ids|migrate-ids`, `kb source import|ingest`,
`kb knowledge lint|resolve|path|neighbors|candidates|provenance|export|check-import`,
`kb lint`, `kb index build|refresh`, `kb search`, `kb graph path`, draft-only
`kb compile preview|stage|show`, reviewed `kb proposals`/`kb review`/`kb apply`/`kb recover`,
read-only `kb sync verify`, optional `kb cache status|populate|gc`, and offline
`kb eval run|report|compare`.

The foundation also ships HHKR contracts (canonical note versus derived structural
node, `DocumentTree`, derived index fingerprints, grounded retrieval results, context
budgets and L0–L3 escalation). They are interfaces and validation only; the Markdown
AST/tree belongs to v1-02, typed graph/provenance to v1-03 and retrieval to v1-04.

Later v1 (not yet implemented): `kb analyze`, `kb sync status`, plus optional provider
qualification and comparative retrieval benchmarks.

## Constraints

- Linux-first; XDG config/cache/data/state; UTF-8; no GUI requirement.
- Only OSI-approved, hash-pinned open-source dependencies; no proprietary SDK/SaaS.
- Git enabled, `main` only; no branches, worktrees, PRs or automatic push.
- Notes use stable UUIDv4 YAML `id`; source/chunk namespaces are separate.
- Every persistent knowledge write requires digest/revision-bound human approval and a
  sole `ChangeApplier`.
- Network off by default; model output is inert and never grants tools or permissions.
