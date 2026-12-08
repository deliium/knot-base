# Knot Base — Minimal Linux Threat Model

Scope: the v1 foundation. Trusted: the local user and the normal-user processes they
start. Untrusted: imported source bytes, Markdown/YAML/HTML/PDF metadata, attachment
contents, model prompts and outputs, Git contents from other devices, path strings in
requests, and any future network response.

Out of scope: malicious Python running as the same Unix user, a compromised kernel or
firmware, physical access, and deliberate edits the user makes in another editor.
Indices and logs are not authoritative; the canonical Git vault is.

## Assets

- Original source material and archived attachments.
- Canonical notes and their stable UUIDv4 identity.
- Approval authority and review decisions.
- Secrets, tokens and paths to private data.
- Local recovery journals, audit records and backup state.

## Threat register

| ID | Untrusted input / threat | Asset affected | Mitigation | Verification / owner |
|---|---|---|---|---|
| T1 | Markdown/YAML/HTML/PDF executes code, renders active content, fetches remote resources or expands entities | User process, sources | Treat all as input data. Bounded parsers, no HTML rendering, no external entity fetch, safe YAML loader (no arbitrary tags/aliases), size limits; typed issue and original retained | 02/03 parser tests; foundation documents the boundary |
| T2 | Path traversal, absolute paths, NUL/backslash tricks, `.`/`..`, symlinks, FIFOs, devices, hard links or multiply linked write targets | Vault, host files | Checked `VaultRelativePath`; descriptor-relative `O_NOFOLLOW` opens; pin then reopen via `/proc/self/fd`; reject non-regular, cross-device, multiply linked targets; apply-time root anchoring in 05 | `tests/unit/test_safe_read.py`, Task 5; 05 apply tests |
| T3 | Symlink/name swap between validation and open | Vault | Pin `O_PATH` descriptor, re-check device/inode/type, reopen only the pinned descriptor; fail closed if procfs is unavailable | `test_safe_read.py` swap/barrier cases |
| T4 | Config injection, oversized or malformed TOML, unknown keys, unsafe permissions | Local runtime, secrets | 64 KiB cap, strict schema, unknown-key failure, owner and group/world-write checks; absent config is normal | Task 5 `test_runtime.py`; Task 6 doctor tests |
| T5 | Model prompt or output selects permissions, destinations, commands, credentials or tools | Approval authority, vault | Model output is inert text. Ports expose no permission, tool, path or credential fields. Explicit user policy is validated outside the model | Phase 3 protocol tests; 07 hostile-output tests |
| T6 | Missing, forged, replayed or stale approval; root directory substituted at the same path | Canonical notes | High-entropy in-process permit bound to change digest, scope, session challenge and checkout device/inode; single claim; replay only returns a verified `already_applied`; `STALE_REVISION` on changed base/Git HEAD/bytes | `tests/unit/test_approval.py`; Task 8/9 |
| T7 | Direct write bypasses `ApprovalGateway`/`ChangeApplier` through a provider or composition | Canonical notes | Only the apply bundle receives the applier; AST import/capability guard; providers never receive vault root handles | `tests/architecture/test_write_boundary.py` |
| T8 | Git divergence, conflicted index, case-folding collisions, destination collisions or overwritten attachments | Canonical vault | Bind approval to exact revision and Git HEAD; reject collisions case-insensitively; journal and preimages; stop as `RECOVERY_REQUIRED`; never reset Git or overwrite unknown bytes | Task 8 contract; 05/08 gates |
| T9 | Secret, prompt, source bytes, absolute path or traceback leaks through logs/CLI JSON | Secrets, privacy | Fixed allowlisted log fields, no free text, redacted structured stderr, fixed public error messages; JSON projects only documented keys | `tests/unit/test_diagnostics.py`, Task 6 integration |
| T10 | Network access or hosted dependency occurs implicitly | Sovereignty, offline reproducibility | Default offline; config opt-in alone performs no I/O; no provider imports at startup; CI runs in a network namespace; socket spies in tests | Task 6/11, 07 consent tests |
| T11 | Dependency with unknown, non-OSI or incompatible license is installed | Legal/redistribution | Offline license ledger, exact artifact hashes, SPDX review, fail-closed gate; official public-domain SQLite/FTS5 is admitted explicitly by ADR 0009 while other candidates remain individually gated | `tests/unit/test_dependency_gate.py`, `tests/integration/test_doctor.py` |
| T12 | Malicious or oversized source causes unbounded memory/CPU or code execution in tests | CI, user process | Bounded reads and parser limits; synthetic fixtures only; no real corpus; deterministic properties | Task 5 `test_safe_read.py`; 03 parser bounds |
| T15 | v1-02 inventory/parser reads a symlinked, hard-linked, special or cross-device target | Vault, host files | Descriptor-relative walker, `O_NOFOLLOW`, pinned reads, skip-and-report diagnostics | `tests/unit/test_safe_walk.py`, `test_safe_read.py` |
| T16 | YAML/HTML active content or prompt injection in imported Markdown | User process, tools | Bounded non-resolving YAML subset; HTML drops script/style/iframe/object with diagnostics; no execution or fetch | `tests/unit/test_frontmatter.py`, `test_importers.py` |
| T17 | v1-02 logs or JSON leak source text, link targets or absolute paths | Privacy | Allowlisted log fields; explicit public projections; no heading text or destinations in CLI JSON | `tests/integration/test_vault_inspect_cli.py`, `test_v1_02_acceptance.py` |
| T18 | Derived cache writes escape XDG or become a canonical writer | Canonical vault | One allowlisted writer, key validation, XDG/vault isolation, atomic `0600` writes | `tests/architecture/test_derived_write_boundary.py`, `test_derived_store.py` |
| T19 | Git probe refreshes the index or mutates the worktree | Canonical vault | Fixed read-only verbs, `GIT_OPTIONAL_LOCKS=0`, `--no-optional-locks`, index hash check | `tests/unit/test_git_state.py` |
| T20 | PDF/DOCX parser is adopted informally or produces lossy Markdown | Legal, evidence | Qualification record with a single decision line; default `UNAVAILABLE` refusal | `tests/unit/test_pdf_docx_gate.py` |
| T21 | A hand-authored record claims `accepted`/`verified` without a matching decision, or reuses an old decision after editing the claim/evidence | Canonical knowledge, review authority | Independent publication/status axes; subject and evidence digests recalculated; endpoint claim-binding digests; invalid verification is quarantined and never traversed | `tests/integration/test_knowledge_snapshot.py`, `test_knowledge_cli.py` |
| T22 | Stale source/note anchor is silently reused after edits, or a missing image/original goes unreported | Evidence, editorial preservation | Snapshot digest before offsets, exact node containment, excerpt digest, asset hashes; `stale|missing|invalid` diagnostics; archive-only historical label; no re-anchoring | `tests/property/test_provenance_anchors.py`, portability tests |
| T23 | Graph traversal explodes, invents an edge, leaks excerpt text or follows an inferred candidate as confirmed | User process, privacy, trust | Confirmed-only adjacency; hard depth/node/edge caps; deterministic BFS; explicit no-path/budget/incomplete states; opt-in 8 KiB inert excerpts; no auto-listing | `tests/property/test_knowledge_graph_bounds.py`, `test_knowledge_graph.py` |
| T24 | Git merge conflict, duplicate UUID or unreadable legacy record is parsed as valid metadata | Canonical knowledge | Duplicate keys/ids and Git markers refused; legacy views read-only; blocking lint; export fails rather than dropping quarantined bytes; no write path | `tests/unit/test_knowledge_codec.py`, portability tests |
| T25 | Stale or corrupt derived index returns authoritative-looking hits after an edit, rename or failed refresh | Trust, editorial preservation | Immutable generation per snapshot; per-note fingerprints; read-only `mode=ro`, shared/exclusive `flock`, hot-journal rejection; every row re-grounded against note hash/tree/span before citation; atomic rebuild | `tests/integration/test_retrieval_index.py`, `tests/integration/test_retrieval_snapshot.py` |
| T26 | Source text or a retrieved snippet changes permissions, executes code or is mistaken for a fact | User process, approval authority | Results are inert data; no tool/network/writer capability in retrieval; graph uses confirmed relations only; candidates and exploratory dense hints are labelled; strict context budgets and citations | `tests/integration/test_retrieval_context.py`, `tests/integration/test_retrieval_graph.py`, `tests/integration/test_retrieval_cli.py` |
| T27 | Query text, snippets, SQL or private paths leak through telemetry | Privacy | Allowlisted, redacted structured stderr; `--json` is an explicit result projection; index adapter has no vault handle | `tests/integration/test_retrieval_cli.py`, `tests/unit/test_diagnostics.py` |
| T28 | Compiler rendering silently drops or rewrites tables, code, formulas, diagrams, citations, assets or footnote definitions | Editorial preservation | Byte-slice copy pieces, protected-kind checks, element-level lineage, asset hash re-check and a `blocked` status for unresolved unique material; no semantic "lossless" claim | `tests/unit/test_compiler_render.py`, `tests/unit/test_compiler_snapshot.py` |
| T29 | A compiler draft is mistaken for an approved change, or a corrupt/stale draft is shown/applied | Canonical vault, trust | Draft-only envelope; no writer/permit in compiler paths; version/report/blob digests verified on load; `blocked` has no actionable ChangeSet; v1-06 rechecks live preconditions | `tests/unit/test_compiler_render.py`, architecture write-boundary tests |
| T30 | Optional inference exfiltrates source content, ignores consent or accepts forged tool/path/output | Privacy, approval authority | Offline default; loopback-only local origin; explicit HTTPS remote with `allow_remote` and cost ceiling; per-attempt digests/consent; exact-body sends; closed JSON schema; no tools/paths/IDs; redaction and no body logging | `tests/unit/test_compiler_inference.py` |
| T13 | Fixture or CI executes code from the live checkout instead of an approved export | CI, release evidence | Operator-installed launcher, `git archive` export, network namespace, installed-wheel origin checks, no scripts from the working tree | Task 11 `test_installed_cli.py` and sentinels |
| T14 | Loss of local state silently rewrites canonical content | Canonical vault | Runtime is rebuildable; recovery records take precedence over cleanup; canonical vault wins | 05/08 gates; documented in ADR 0003 |

## Residual risks

- A same-UID attacker can bypass Python-level checks. The boundary is a normal-user
  scaffold, not a sandbox.
- Hash equality proves bytes, not meaning. A human reviewer remains responsible for
  editorial and semantic preservation.
- POSIX multi-file rename is not atomic for external readers. v1-06 uses a durable journal,
  no-clobber primitives, a cooperating-process lease and explicit rollback/finalisation,
  but Obsidian/Git/sync should be paused during the short apply window.
- Cooperative advisory locks are not honoured by arbitrary external writers. Same-UID
  hostile code, raw Git pulls or an editor writing mid-transaction can still observe or
  interfere with intermediate state; recovery preserves evidence and refuses ambiguous
  objects instead of overwriting them.
- First-party `LICENSE` is CC0-1.0, which is not OSI-approved. Any public release that
  claims OSI licensing must resolve this separately from dependency admission.
