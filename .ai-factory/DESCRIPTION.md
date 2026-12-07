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

## Repository structure

```text
src/knot_base/
  cli.py            argparse edge and output projection
  diagnostics.py    injected clock/id, structured redacted logging
  bootstrap.py      sole composition root (read/review/apply bundles)
  ports.py          provider Protocols
  domain/           results, identity, records, changes, structure, indexes, retrieval, context (stdlib only)
  application/      use cases (approval-aware workflow)
  runtime/          XDG paths, settings, guarded reads, doctor
tools/              offline dependency/license gate and bootstrap
requirements/       platforms, hashes, license ledger
tests/              unit, property, architecture, integration, fixtures
docs/               vision, architecture, ADRs, threat model, format, development
ci/                 offline Linux runner and systemd templates
```

## Commands

Current: `kb --help`, `kb version`, `kb doctor [--vault ABSOLUTE_PATH] [--json]
[--verbose]`, `kb vault inspect|parse|structure|ids`, `kb source import`,
`kb knowledge lint|resolve|path|neighbors|candidates|provenance|export|check-import`,
`kb index build`, `kb search`, `kb graph path`.

The foundation also ships HHKR contracts (canonical note versus derived structural
node, `DocumentTree`, derived index fingerprints, grounded retrieval results, context
budgets and L0–L3 escalation). They are interfaces and validation only; the Markdown
AST/tree belongs to v1-02, typed graph/provenance to v1-03 and retrieval to v1-04.

Later v1 (not yet implemented): `kb vault inspect`, `kb source stage`, `kb analyze`,
`kb proposals list|show|review`, `kb apply`, `kb recover`, `kb index rebuild`,
`kb search`, `kb sync status`.

## Constraints

- Linux-first; XDG config/cache/data/state; UTF-8; no GUI requirement.
- Only OSI-approved, hash-pinned open-source dependencies; no proprietary SDK/SaaS.
- Git enabled, `main` only; no branches, worktrees, PRs or automatic push.
- Notes use stable UUIDv4 YAML `id`; source/chunk namespaces are separate.
- Every persistent knowledge write requires digest/revision-bound human approval and a
  sole `ChangeApplier`.
- Network off by default; model output is inert and never grants tools or permissions.
