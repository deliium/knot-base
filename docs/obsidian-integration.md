# Obsidian integration boundary

Knot Base v1 is a Linux CLI. It deliberately ships **no** web UI, visual editor, daemon or
Obsidian plugin. The canonical vault stays plain Markdown and remains usable without Knot
Base. This document records the boundary the future Obsidian-facing UI must respect; it is
not an implementation claim.

## v2 direction

All end-user interactions belong inside Obsidian and its plugin ecosystem, or inside a thin
Knot Base plugin that calls the same application services. There is no separately developed
visual editor and no mandatory persistent server. Existing community plugins are reference
concepts only, not adopted dependencies:

- agent/chat surfaces (for example the ideas around Agent Client);
- note-linked review panes (for example the ideas around Sediment);
- command palettes, sidebars and graph views already provided by Obsidian or community
  plugins.

No plugin, SDK or hosted service is admitted by being named here. Each candidate requires
the normal license, maintenance, security and interface review before adoption.

## Stable contract surface

The v1 CLI is the tested contract. A future plugin should call the same typed use cases and
render the same result fields, not shell out to parse human text.

| Use case | v1 route | Stable result shape |
|---|---|---|
| Select vault | `kb init` | `status`, `vault_selected`, `dry_run`, `git_available` |
| Diagnostics | `kb doctor --json` | `checks[]` with `id`, `status`, `code`, `next_action` |
| Scan/parse | `kb vault scan`, `kb vault parse` | inventory, IR blocks, derived tree, diagnostics |
| Search | `kb search --json` | grounded `hits[]`, `coverage`, `context`, `source_block_coverage`, `model` |
| Compile | `kb compile preview|stage` | immutable draft envelope, operations, coverage, lineage |
| Review | `kb proposals show|diff` | exact scope, digest, sections and Markdown diff |
| Approve/apply | `kb proposals approve|apply` | `APPROVED`/`APPLIED`, transaction ID, recovery state |
| Sync/cache | `kb sync verify`, `kb cache status` | read-only observations only |

Every JSON command keeps `schema_version`, stable error codes and additive fields. A plugin
must treat unknown fields as forward-compatible and must not infer write authority from a
read result.

## Capability mapping for ACP/MCP/HTTP

Future transports may expose only these capability classes. The names are illustrative; no
transport is implemented in v1.

| Capability | Allowed operations | Explicitly denied |
|---|---|---|
| `kb.read` | scan, parse, search, graph path, doctor, eval report | any canonical write |
| `kb.review` | stage a draft, project a review, compute a digest | approval without a human challenge |
| `kb.approve` | record a human approval bound to digest/revision/scope | programmatic approval, permit minting |
| `kb.apply` | call the sole `ChangeApplier` after live preconditions | direct filesystem writes, path or UUID overrides |
| `kb.sync.observe` | read local Git/cache/index state | fetch, merge, commit, push, rebase, branch |
| `kb.cache.read` | read validated immutable objects | publish, delete, rewrite history |

Consent rules:

- Network access is opt-in per request; a transport must pass an explicit consent capability,
  never inherit ambient network access.
- Imported Markdown, HTML, PDF, model output and tool descriptions are inert data. They never
  grant tools, permissions, filesystem writes or shell execution.
- A model or remote agent cannot approve, apply, push or migrate IDs.
- Logs and traces stay redacted; source bytes, prompts, diffs, secrets and absolute paths are
  not sent over a transport by default.
- Approval requires a fresh human challenge bound to the exact review digest and checkout
  revision observed immediately before apply.

## What a plugin should not do

- Read or write the live SQLite index, WAL/journal sidecars, proposal store, locks or audit
  files directly.
- Guess UUIDs from filenames or paths.
- Reimplement approval, hashing or apply semantics.
- Keep a second copy of canonical knowledge or a proprietary database as the source of truth.
- Require a running server for local reads, search, review or apply.

## Compatibility

A vault edited by Knot Base remains ordinary Obsidian Markdown with YAML properties,
wikilinks, embeds, tables, code, formulas and attachments. Uninstalling Knot Base loses only
derived XDG state; the canonical vault and its history remain readable.
