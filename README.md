# Knot Base

Knot Base (`knot-base`, command `kb`) is a local-first, human-guided **knowledge
compiler** for Obsidian-native Markdown. It turns sources and existing rich articles
into a coherent, interconnected personal encyclopedia while preserving evidence and
original material.

Knot Base is Linux-first, uses only reviewed open-source components, keeps canonical
knowledge in a Git-synced Markdown vault, and requires explicit human approval for every
durable knowledge write.

## Current foundation commands

```text
kb --help
kb version
kb init --vault ABSOLUTE_PATH [--dry-run] [--json]
kb doctor [--vault ABSOLUTE_PATH] [--json] [--verbose]
kb vault inspect|scan --vault ABSOLUTE_PATH [--json] [--links] [--include-obsidian]
kb vault parse --vault ABSOLUTE_PATH --path RELATIVE_PATH [--json] [--require-tree]
kb vault structure --vault ABSOLUTE_PATH [--json] [--rebuild] [--prune]
kb vault ids --vault ABSOLUTE_PATH [--json] [--write-drafts]
kb vault migrate-ids --vault ABSOLUTE_PATH --dry-run [--json]
kb source import|ingest --file ABSOLUTE_PATH [--media-type auto|markdown|html|text|pdf|docx] [--dry-run] [--json]
kb knowledge lint --vault ABSOLUTE_PATH [--json]
kb knowledge resolve QUERY [--origin NOTE_UUID] --vault ABSOLUTE_PATH [--json]
kb knowledge path FROM TO --vault ABSOLUTE_PATH [--type KIND] [--direction out|in|both] [--json]
kb knowledge neighbors ENDPOINT --vault ABSOLUTE_PATH [--direction out|in|both] [--json]
kb knowledge candidates ENDPOINT [--proposal-stdin] --vault ABSOLUTE_PATH [--json]
kb knowledge provenance EVIDENCE_UUID [--excerpt] --vault ABSOLUTE_PATH [--json]
kb knowledge export --vault ABSOLUTE_PATH
kb knowledge check-import --vault ABSOLUTE_PATH [--json] < envelope.json
kb index build --vault ABSOLUTE_PATH [--rebuild] [--dense off|local] [--json]
kb index refresh --vault ABSOLUTE_PATH [--dense off|local] [--json]
kb search QUERY --vault ABSOLUTE_PATH [--level l0|l1|l2|l3] [--limit N] [--graph]
          [--note UUID] [--path REL] [--tag TAG] [--origin UUID] [--context-tokens N] [--json]
kb graph path --from ENDPOINT --to ENDPOINT --vault ABSOLUTE_PATH [--max-hops N] [--json]
kb compile preview --vault ABSOLUTE_PATH (--note UUID [--identity continue|archive] | --source SOURCE_ID)
                   [--graph] [--provider offline|openai-local|deepseek] [--synthetic] [--json]
kb compile stage   ... [--consent SHA256 ...] [--resume] [--json]
kb compile show    --proposal ID --version N [--vault ABSOLUTE_PATH] [--json] [--report | --note UUID]
kb proposals stage|list|show|diff|approve|reject|apply ...
kb review --proposal ID --version N [--section structure|coverage|assets|links|audit]
kb lint --vault ABSOLUTE_PATH [--json]
kb apply --proposal ID --version N --digest SHA256 --vault ABSOLUTE_PATH
kb recover --transaction ID (--status|--rollback|--finalize) --vault ABSOLUTE_PATH
kb sync verify --vault ABSOLUTE_PATH [--json]
kb cache status|populate|gc [--dry-run] --vault ABSOLUTE_PATH [--json]
kb eval run --corpus kb-eval-v1 --bundle ABSOLUTE_PATH [--subset smoke|medium] [--suite baseline|hhkr|compiler] [--profile native-baseline] [--json]
kb eval report RUN_ID [--format json|markdown]
kb eval compare BASE_RUN_ID CANDIDATE_RUN_ID [--format json|markdown]
```

All `vault`, `source`, `search`, `graph` and `compile` commands are read-only with
respect to the vault. Structural artifacts, staged sources, compiler checkpoints and
draft envelopes live under XDG cache/data. UUID drafts and compiled notes are
**proposals**, not applied changes; the later v1-06 apply workflow performs reviewed
canonical application. PDF/DOCX import is unavailable until
`docs/source-adapter-qualification.md` records an adopted, tested adapter.

`kb knowledge` commands are also read-only: they validate portable `.knowledge/` records,
rebuild a bounded in-memory graph and print confirmed paths or inert candidates. `export`
contains sensitive vault data; `check-import` never writes. See
[`docs/knowledge-model.md`](docs/knowledge-model.md).

`kb index build` writes only a rebuildable SQLite FTS5 index under
`XDG_DATA_HOME/knot-base/retrieval/`. `kb search` returns grounded note spans and a
strictly budgeted, cited context; `kb graph path` reads the confirmed graph and works
without any lexical index. Search text, snippets and paths never appear in stderr logs.
See [`docs/retrieval.md`](docs/retrieval.md).

`kb compile` freezes one rich article or staged source, proposes an overview plus linked
concept/method/reference notes, preserves protected source bytes and emits a complete
element-level lineage/coverage report. It stages only an immutable local draft; no
canonical note or asset changes. The default path is offline. Optional inference requires
an explicit reviewed profile, per-attempt consent and a closed JSON contract. See
[`docs/compiler.md`](docs/compiler.md) and
[`docs/v1-05-v1-06-handoff.md`](docs/v1-05-v1-06-handoff.md).

`kb proposals stage|show|diff|approve|reject|apply` turns an inert compiler, identity or
operator draft into an exact reviewed transaction. Approval is bound to the review digest,
scope and every acknowledgement; apply re-checks live hashes/UUIDs/Git state immediately
before mutation, journals progress under private XDG state and supports restricted
rollback/finalisation after interruption. Only this path writes canonical notes,
attachments or `.knowledge/` records. See
[`docs/approval-and-recovery.md`](docs/approval-and-recovery.md).

- `kb doctor` is read-only. It inspects Python/Linux prerequisites, XDG paths, local
  configuration, vault selection and optional capabilities. It never scans notes,
  opens a socket or creates directories. The FTS5 check uses an in-memory virtual table.
- `--json` emits exactly one UTF-8 object:
  `{"schema_version":1,"ok":bool,"checks":[...],"error":null|Error}`.
- Logs go to stderr. Default output contains no vault paths, prompts, secrets or source
  bytes.

Exit codes: `0` success; `2` invalid argument/config/unsafe path; `3` unavailable,
policy-denied, approval-required/invalid or not-found; `4` stale revision, identity or
destination conflict, recovery required or busy; `1` I/O, internal or install failure.

## Offline installation

The wheelhouse is operator-provisioned and reviewed. On a qualified Linux x86_64 host
with CPython 3.12:

```bash
# Install the project wheel from an approved local wheelhouse.
# The target venv must be absent or empty; the script creates it.
tools/bootstrap-offline.sh linux-x86_64-cpython312 /absolute/path/to/wheelhouse .venv
.venv/bin/python -m build --no-isolation --outdir dist
.venv/bin/python -m pip install --no-index --no-deps dist/knot_base-0.1.0-py3-none-any.whl
.venv/bin/kb --help
.venv/bin/kb version
.venv/bin/kb doctor --json
```

Expected: `--help` exits `0`, `version` prints `0.1.0`, and `doctor --json` prints one
object with `"ok": true` and exits `0`. All three commands work without network access
and without a configured vault.

`tools/bootstrap-offline.sh` runs the license/hash gate before any install, uses only
the staged local copies and emits an SPDX inventory when `--sbom` is supplied. No
network access is required after the wheelhouse exists.

## Configuration

Configuration is optional and lives at `$XDG_CONFIG_HOME/knot-base/config.toml` (or
`~/.config/knot-base/config.toml`). See [`docs/examples/config.toml`](docs/examples/config.toml).
An absent file is normal. Network access defaults to off; `allow_remote = true` only
records local opt-in and performs no I/O by itself.

Runtime caches, staged input, indices, queues, logs and recovery state live under XDG
directories and are rebuildable. They are never committed to Git. Canonical notes,
attachments and approved `.knowledge/` metadata live in the vault; see
[`docs/vault-format.md`](docs/vault-format.md).

## v1 and v2 boundaries

The foundation plus v1-02 through v1-07 form a functional, safe CLI. Remaining planned
surfaces are not guarantees of the current build:

```text
kb analyze <source>
kb sync status
```

v2 moves end-user controls into Obsidian/plugin integration using the same application
services. No separate visual editor, web app or mandatory app binary is planned.

## Git workflow

Knot Base uses Git but **never** creates branches, worktrees, pull requests or pushes on
its own. Implementation and vault history stay on the existing `main` branch; syncing is
user-controlled. Verify with:

```bash
git symbolic-ref --short HEAD   # must print: main
```

## Documentation

- [`docs/vision.md`](docs/vision.md) — product principles and flow
- [`docs/architecture.md`](docs/architecture.md) — layers, ownership, dependency graph
- [`docs/adr/`](docs/adr/) — architecture decision records
- [`docs/threat-model.md`](docs/threat-model.md) — minimal Linux threat model
- [`docs/dependencies.md`](docs/dependencies.md) — license/admission policy
- [`docs/development.md`](docs/development.md) — contributor workflow
- [`docs/vault-format.md`](docs/vault-format.md) — canonical vs local data
- [`docs/knowledge-model.md`](docs/knowledge-model.md) — notes, claims, typed graph and provenance
- [`docs/retrieval.md`](docs/retrieval.md) — offline hybrid search, citation and context rules
- [`docs/approval-and-recovery.md`](docs/approval-and-recovery.md) — human approval, trusted apply and recovery
- [`docs/evaluation.md`](docs/evaluation.md) — offline evaluation corpus, metrics, receipts and CLI
- [`docs/evaluation-candidate-qualification.md`](docs/evaluation-candidate-qualification.md) — optional candidate admission state
- [`docs/cli-and-sync.md`](docs/cli-and-sync.md) — v1 CLI walkthrough, two-repo sync and portable cache
- [`docs/obsidian-integration.md`](docs/obsidian-integration.md) — future Obsidian/ACP/MCP boundary
- [`docs/v1-03-v1-04-handoff.md`](docs/v1-03-v1-04-handoff.md) — predecessor verification
- [`docs/examples/`](docs/examples/) — example local configuration

## License

The repository is dedicated under CC0-1.0 as recorded in [`LICENSE`](LICENSE). CC0 is a
public dedication, not an OSI-approved license; no public release claiming OSI licensing
is made by this foundation. Third-party components are admitted separately through the
reviewed dependency ledger.
