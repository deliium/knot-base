# v1 CLI, local sync and portable cache

Knot Base v1 is a local Linux CLI. The canonical vault stays plain Obsidian Markdown in
Git; every other index, cache, queue, lock and log is rebuildable under XDG. There is no
daemon, hosted service, web UI or required model.

## Install

Use a reviewed wheel or the source tree with Python 3.12+:

```bash
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/kb version
.venv/bin/kb doctor --json
```

`pipx install .` or `uv tool install .` works the same way on Arch-derived and mainstream
Linux. PDF/DOCX import, local embedding weights and external providers are optional and
stay `UNAVAILABLE`/`NOT TESTED` until separately admitted.

## Stable command surface

`kb version`, `doctor`, `init`, `vault scan|inspect|parse|structure|ids|migrate-ids`,
`source import|ingest`, `knowledge ...`, `lint`, `index build|refresh`, `search`,
`graph path`, `compile preview|stage|show`, `proposals stage|list|show|diff|approve|reject|apply`,
`review`, `apply`, `recover`, `cache status|populate|gc`, `sync verify`, and
`eval run|report|compare` form the v1 subset. Experimental or qualification-only routes
are labelled in their help text.

- `--vault ABSOLUTE_PATH` selects a vault for one command.
- `--json` emits one versioned object; text output is for humans.
- `--offline`, `--no-llm` and `--max-cost 0` are explicit zero-external-spend controls.
  A positive `--max-cost` is refused until an admitted adapter can enforce it.
- `--dry-run` is meaningful only for `init`, source ingest, migration reporting and cache GC.

## First run

```bash
kb init --vault /path/to/ObsidianVault --dry-run
kb init --vault /path/to/ObsidianVault
kb doctor --vault /path/to/ObsidianVault --json
kb vault scan --vault /path/to/ObsidianVault --json
kb index build --vault /path/to/ObsidianVault --json
kb search "atlas" --level l1 --vault /path/to/ObsidianVault --json
```

`init` only writes `$XDG_CONFIG_HOME/knot-base/config.toml`. It never creates a vault,
`.knowledge/`, `.git` or a branch. Selecting a different vault is refused until the
operator changes the configuration deliberately.

## Authoring and repeat

```bash
kb compile stage --note <UUID> --offline --no-llm --max-cost 0 --vault "$VAULT" --json
kb proposals stage --origin compiler --proposal <ID> --version <N> --vault "$VAULT" --json
kb review --proposal <ID> --version <N> --section coverage --vault "$VAULT"
kb proposals diff --proposal <ID> --version <N> --vault "$VAULT"
kb proposals approve --proposal <ID> --version <N> --digest <DIGEST> --vault "$VAULT"
kb proposals apply --proposal <ID> --version <N> --digest <DIGEST> --vault "$VAULT"
kb index refresh --vault "$VAULT" --json
```

The compiler publishes typed lineage records under
`.knowledge/{sources,evidence,transformations,events}/` inside the same reviewed
ChangeSet. A fresh-XDG rerun against the unchanged source reuses the prior output UUIDs
and reports `no_changes`; it does not create duplicate notes. Ambiguous lineage is
refused. Human approval and the sole `ChangeApplier` remain mandatory for every write.

## Two-repo sync tradeoffs

- **Canonical repo:** approved Markdown, attachments and `.knowledge/` records. This is
  the only authoritative repository.
- **Optional private cache repo:** immutable content-addressed computation objects only
  (`objects/<first-two>/<key>/{manifest.json,payload.json}`). It never contains notes,
  spans, prompts, logs, SQLite, WAL/journal files, locks, queues, secrets or live jobs.
- Each device keeps its own XDG runtime. Do not share a live SQLite database, state
  journal or proposal store between clones.
- `kb sync verify` is read-only. It compares `HEAD` with the last locally observed
  `refs/remotes/origin/main`; it never fetches, commits, merges, rebases or pushes.
- Recommended workflow: one writer at a time, pull/fetch explicitly, review before
  approving, and re-baseline proposals after a pull. Concurrent approvals are not a
  distributed lock and are not safe to merge automatically.

## Optional portable cache

The cache is disabled unless `config.toml` names an existing private `main` Git checkout
and a reviewed 64-hex scope ID:

```toml
[cache]
checkout = "/path/to/private/knot-base-cache"
scope_id = "<reviewed per-vault opaque id>"
```

```bash
kb cache status --vault "$VAULT" --json
kb cache populate --note <UUID> --vault "$VAULT" --json
kb cache gc --dry-run --vault "$VAULT" --json
```

The first artifact is deterministic protected-block statistics. A cache hit is advisory
coverage only: it cannot provide spans, authorize edits or replace lineage. Mismatched,
corrupt or absent objects fall back to local computation. GC is dry-run only; Knot Base
never deletes objects or rewrites history.

## Diagnostics

`kb doctor --vault ... --json` reports Python/Linux/XDG/config/vault/network/FTS5 plus
`index` state (`ok`, `INDEX_MISSING`, `INDEX_STALE`, or a typed failure). `search`
reports the requested/effective retrieval level, feeds, context budget/usage, coverage,
model availability and grounded citations or explicit abstention. No diagnostic creates
a database or writes a directory.

## v2 boundary

v1 deliberately has no web UI or separate visual editor. v2 is expected to put controls
inside Obsidian/plugins (or a thin Knot Base plugin) over the same application services.
ACP/MCP/HTTP-compatible seams may be documented later, but no mandatory server, daemon or
GUI is added in v1.

## Known limits

- L0/L1 are implemented and tested; L2/L3, rerankers and document embeddings remain
  optional and `NOT TESTED`.
- PDF/DOCX parsing remains unavailable unless a source adapter is admitted.
- Real dense/LLM models and candidate retrieval frameworks are not required and are not
  claimed as verified.
- Qualified wheelhouse, network-isolated installed CI, both distro installs, exact
  runtime provenance and the first-party `CC0-1.0` disposition remain operator release
  gates; see [`release-readiness.md`](release-readiness.md).
