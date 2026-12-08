# Approval, apply and recovery

v1-06 is the only module allowed to write canonical vault content. Retrieval, parsing,
compilation, graph extraction, indexing, embeddings and any optional model can only
produce inert data. A human confirms the exact reviewed revision immediately before the
sole trusted writer runs.

## Review workflow

```bash
kb compile stage --vault /path/to/vault --note <uuid> --json
kb proposals stage --origin compiler --proposal <id> --version <n> --vault /path/to/vault --json
kb proposals show --proposal <id> --version <n> --section structure --vault /path/to/vault
kb proposals diff --proposal <id> --version <n> --vault /path/to/vault
kb proposals approve --proposal <id> --version <n> --digest <sha256> --vault /path/to/vault
kb proposals apply   --proposal <id> --version <n> --digest <sha256> --vault /path/to/vault
kb proposals reject  --proposal <id> --version <n> --digest <sha256> --reason "..." --vault /path/to/vault
```

`reject --exclude <op-id> ...` selects a revalidated child revision. The parent is
rejected, the child has a fresh digest and never inherits approval.

`stage` accepts three origins:

| Origin | Selector | Notes |
|---|---|---|
| `compiler` | `--proposal`, `--version` | Requires the strict v2 compiler review manifest. Legacy drafts are inspectable but not applicable. |
| `identity` | `--draft-set <sha256>` | Splices only an exact `id:` scalar or insertion; the rest of the note is byte-identical. |
| `operator` | `--manifest <absolute path>` | Typed `ATTACH`, `DELETE`, `MOVE`, `ARCHIVE`, `RELINK`, `PUBLISH_METADATA`. No URLs or executable actions. |

## Trust boundary

- Approval binds the exact review digest, projection digest, scope paths, projection
  version and every acknowledgement.
- `kb proposals apply` opens a fresh controlling-TTY challenge. Persistent approval is
  prior intent only; it is not an apply credential. There is no `--yes`, piped consent or
  environment consent.
- The writer re-checks checkout device/inode, Git HEAD, index digest, live UUIDs, hashes,
  destination absence and every staged postimage before the first user-file effect.
- A changed source, attachment, proposal, approval or Git state blocks before mutation and
  reports `STALE_REVISION`, `APPROVAL_INVALID`, `GIT_CONFLICT` or `DESTINATION_CONFLICT`.
- The transaction journal lives under private XDG state, not in Git. The vault remains the
  source of truth.

## Git and external editors

Apply is main-only. The preflight refuses detached/unborn/non-main checkouts, active
merge/rebase/sequencer states, unmerged stages, index/ref locks, linked worktrees,
submodules, sparse/split-index layouts, configured filters/drivers and paths already
changed by the transaction scope; the index digest is compared before and after the
observation. Git is never modified: no
`add`, `commit`, `reset`, `clean`, `fetch`, `pull`, `push`, branch or worktree creation.

POSIX multi-file rename is **not** atomic. Pause Obsidian, Git synchronisation and other
external writers during the short apply/recovery window. Knot Base serialises cooperating
processes with an advisory lock on the vault root; raw editors and Git do not honour that
lock.

## Filesystem and identity rules

- Canonical note UUIDs remain stable across rename, restructure and archive. New notes get
  fresh UUIDv4 values. A UUID migration requires an explicit reviewed edit.
- `DELETE` is removal from the working knowledge path, not permanent destruction: a
  verified original must already exist in `.knowledge/originals/sha256/<hash>`. The writer
  quarantines the removed object instead of unlinking it.
- Derived structural node IDs, retrieval generations and source spans are review evidence
  only; they never replace canonical UUIDs.
- Rich content (tables, formulas, fenced code, diagrams, embeds, citations, backlinks) is
  preserved byte-for-byte or flagged for review. Conflict markers and malformed
  frontmatter block apply.
- New unresolved links and lost protected constructs (tables, code, formulas, images,
  callouts) become explicit approval acknowledgements; previously broken unrelated links
  remain warnings.

## Reserved scratch and journal

`.kb-txn` at the vault root is reserved. It is excluded from coherent inventories while
active; any unexpected object at that name, or an existing scratch directory without its
own marker, blocks preflight. Transaction metadata, audit and preimages live under XDG
state; postimages are copied into private same-device `.kb-txn/staging/<transaction>/`
scratch before any canonical write, then removed only after a verified terminal record.
A pending transaction blocks another apply.

```bash
kb recover --transaction <id> --status    # read-only observation
kb recover --transaction <id> --rollback  # interactive compensating recovery
kb recover --transaction <id> --finalize  # reconcile a durable terminal record
```

`--status` never mutates files or the journal. `--rollback` is only for transactions that
never durably committed; it restores the captured preimages in reverse order. A durable
`COMMITTED` record is never rolled back — use a fresh reviewed ChangeSet instead.
`--finalize` preserves the terminal record and retained originals, removes verified
transaction-owned scratch, and never re-executes the proposal.

Crash example:

```text
PREPARING
PREPARED
STEP_INTENT(1, install)
STEP_DONE(1)
STEP_INTENT(2, quarantine)
[crash after rename]
```

Recovery observes the moved preimage and writes:

```text
ROLLBACK_INTENT(2) → ROLLBACK_DONE(2)
ROLLBACK_INTENT(1) → ROLLBACK_DONE(1)
ROLLED_BACK
```

A crash after `COMMITTED` verifies and finalises `APPLIED`; it does not roll back.

## Privacy and logging

Normal stderr contains fixed codes and opaque IDs. Exact paths, source excerpts, diff
text, reasons and typed OS error context stay in owner-private local state (`0700`
directories, `0600` files). No credentials, model weights or network calls are required
for review, apply or recovery. Local XDG state, preimages and audit records should be
backed up according to the operator's privacy policy.

## Error codes

| Code | Meaning |
|---|---|
| `APPROVAL_REQUIRED` | Interactive confirmation is missing or declined. |
| `APPROVAL_INVALID` | Digest, revision, scope, challenge or acknowledgement mismatch. |
| `STALE_REVISION` | Vault, proposal, Git HEAD, policy or source changed. |
| `IDENTITY_CONFLICT` | Duplicate, missing, invalid or ambiguous UUID. |
| `DESTINATION_CONFLICT` | A target exists, is unsafe or collides on case/Unicode. |
| `COVERAGE_BLOCKED` | Source elements or evidence coverage are incomplete. |
| `POLICY_DENIED` | Unsafe content, secret policy or unretained destructive removal. |
| `GIT_CONFLICT` | Non-main, conflicted, busy or unsupported Git state. |
| `RECOVERY_REQUIRED` | A pending or unverifiable transaction needs reconciliation. |
| `BUSY` | Another cooperating process holds the vault lock. |
| `UNAVAILABLE` | A required local capability or release gate is unavailable. |

## Offline demonstration

```bash
PATH="$PWD/.venv/bin:$PATH" bash ci/check-v1-06.sh
```

The demonstration uses a scratch vault and XDG roots, stages a real Atlas compiler draft,
shows structure and diff, approves and applies over a synthetic PTY operator, verifies
UUID/table/code/formula/attachment/original preservation, finalises, and proves a second
apply is refused. It performs no network access and does not touch a real vault.

`tests/integration/test_apply_recovery.py` covers interrupted apply, exact rollback and
durable commit finalisation.
