# Knowledge compilation and rich article refactoring

`kb compile` turns one selected rich article or staged source into an immutable **local
draft**: a proposed overview plus linked concept, method or reference notes, with an
element-level lineage report. It never writes canonical vault content. Applying an
approved draft belongs to the later apply workflow (v1-06).

## Commands

```text
kb compile preview --vault ABS (--note UUID [--identity continue|archive] | --source SOURCE_ID)
                   [--graph] [--provider offline|openai-local|deepseek] [--synthetic] [--json]
kb compile stage   ... [--consent SHA256 ...] [--resume] [--json]
kb compile show    --proposal ID --version N [--vault ABS] [--json]
                   [--report | --note UUID]
```

`preview` freezes the subject, groups its sections, performs bounded retrieval and prints
the planned actions. It creates no compiler cache and never sends an inference request.
`stage` performs the same analysis, allocates UUIDv4 values for new notes once per
logical slot, renders exact source slices, validates lineage and publishes a versioned
envelope under XDG data. Re-running with identical inputs returns the same version and
digest. `show` verifies the version, report hash, operation blobs and report binding
before printing anything.

`--report` and `--note` require `--json` and are mutually exclusive. A `--note` selector
returns Markdown read from the bound blob, never from the live vault; for an archive
operation it returns the frozen original bytes.

## Actions

| Action | Meaning |
|---|---|
| `CREATE` | A standalone, self-contained section with complete duplicate checks becomes a fresh UUIDv4 note. |
| `ENRICH` | A uniquely grounded existing note receives the material; its UUID and path are retained. |
| `LINK` | A uniquely identified related note is linked without creating new prose content. |
| `RECONCILE` | Conflicting dated or attributed claims are reported for human review; no automatic winner. |
| `SKIP` | Preamble, duplicate, ambiguous, low-value, stale or unverifiable material stays in the overview. |

A ranked search hit is not proof of a duplicate or of novelty. Partial or truncated
lookups produce `SKIP` with an incomplete-check reason. Self-only hits ground the source
but do not establish novelty.

## Identity and archives

`--identity continue` keeps the original note UUID and path. `--identity archive`
preserves the old UUID with the exact original bytes at a deterministic sibling
`<stem>--original-<uuid-prefix>.md`, gives the new overview a fresh UUIDv4 and path, and
records the inbound link migration as pending review. An archive whose original contains
a self-link that would break is blocked.

## Preservation and coverage

Rendering copies source slices byte-for-byte, including table rows and alignment, fenced
code, Mermaid, formulas, image embeds/captions, callouts and footnote/citation context.
Generated framing (a new frontmatter, signposts, link lines) is tagged separately.

The coverage report classifies every source element as `retained`, `relocated` or
`unresolved`, with destinations measured on the actual output bytes. The report type also
reserves `quoted`, `synthesized` and `omitted_with_reason` for renderers that explicitly
quote, synthesize or justify omission; the current renderer blocks unresolved material
instead of claiming an omission. A copied footnote reference without a local definition in
the same output note blocks the draft. Exact `retained`/`relocated`/`quoted` destinations
are projected into `ChangeSet.evidence_mappings`; richer states remain in the report.
Status is one of:

- `verified_bytes` — every source element maps to an exact byte copy and no warning
  remains;
- `needs_review` — mechanical retention passed, but opaque assets, pending link
  migrations, partial input or other warnings need a human;
- `blocked` — unresolved unique material, protected-byte mismatch, unsafe archive or a
  broken known reference; no actionable ChangeSet is produced.

A passing report is **not** a claim of semantic equivalence or "lossless" meaning.

## Offline and optional inference

The default path is fully offline: CPython standard library, the existing local FTS5
index and the confirmed graph only. No credentials are read and no socket is opened.

An optional `[compiler.inference]` profile can prepare a bounded OpenAI-compatible local
or DeepSeek-compatible request. `openai-local` requires a literal loopback origin;
`deepseek` requires an explicit HTTPS origin, `allow_remote = true`, a positive cost
ceiling and positive `cost_micros_per_request`/`cost_micros_per_output_token` rates so the
worst-case reservation is enforceable before a send. Only loopback is accepted for HTTP.
The transport runs in a killable child with a 10 s attempt deadline and a 30 s invocation
deadline. Every first attempt and optional retry has
its own digest; `stage --consent <digest>` is required per attempt. A preview emits
digests and redaction counts without sending. Provider replies are inert JSON suggestions
with a closed schema; they cannot carry paths, tools, canonical IDs, Markdown operations
or numerical edits.

## Storage

`XDG_DATA_HOME/knot-base/` holds compiler blobs, checkpoints, UUID ledgers, reports and
versioned draft envelopes. `XDG_CACHE_HOME/knot-base/` holds reusable stage checkpoints.
All are rebuildable local state. The canonical vault remains authoritative if state lags.
Corrupt or unreachable draft data fails closed; a checkpoint may be discarded and
recomputed.

## Failure and exit codes

`0` successful preview, staged/no-op draft or verified show; `2` malformed arguments or
configuration; `3` missing/stale index, unavailable capability, missing consent or
not-found; `4` stale revision, conflict, busy lock or blocked coverage; `1` I/O, corrupt
draft or uncertain publication; `130` interrupted before a complete draft was published.

`NO_EVIDENCE`/empty retrieval is not `STALE_REVISION`, and a missing lexical index asks
for an explicit `kb index build`. Logs remain structured and redacted on stderr.
