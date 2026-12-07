# Phase 7: CLI, documentation and acceptance

Plan: [index.md](index.md)
Tasks: 22–25
Depends on: all preceding tasks

## Objective

Expose the complete read-only v1-02 surface, document the contracts and limits, add the
bilingual rich fixture and end-to-end acceptance tests, and finish with verified evidence
and an explicit v1-03 handoff.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/cli.py` | `build_parser`, `_run_doctor`, `_doctor_payload`, `EXIT_CODES`, `main` | Only user-facing output module; extend with vault/source commands. |
| `src/knot_base/diagnostics.py` | `SAFE_OPERATIONS`, `DiagnosticSink` | Add v1-02 operations; keep allowlisted logs. |
| `src/knot_base/application/inventory.py` | `scan_inventory`, `inventory_summary` | `vault inspect` backend. |
| `src/knot_base/application/structure.py` | `scan_structure` | `vault structure` backend. |
| `src/knot_base/application/identity_plan.py` | `build_identity_plan` | `vault ids` backend. |
| `src/knot_base/application/source_import.py` | staging/import functions | `source import` backend. |
| `tests/conftest.py` | `copy_fixture`, `file_hashes`, `deterministic_env` | Read-only and repeatability assertions. |
| `ci/check-linux.sh` | offline wheel CI pattern | Extend with a v1-02 read-only demo. |
| `docs/architecture.md`, `docs/vault-format.md`, `docs/threat-model.md` | Existing boundaries | Update with v1-02 modules, commands and threat evidence. |
| `README.md` | current commands | Add the new read-only commands. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/cli.py` | modify | Add `vault parse`, `vault structure`, `vault ids`, `source import`; shared JSON/error projection. |
| `src/knot_base/runtime/safe_read.py` | modify | Add `read_selected_file` for the explicitly chosen `--file`; regular-file only. |
| `src/knot_base/diagnostics.py` | modify | Add `vault_parse`, `vault_structure`, `vault_ids`, `source_import`. |
| `tests/integration/test_vault_inspect_cli.py` | modify | Add `--links` and shared projection assertions. |
| `tests/integration/test_vault_structure_cli.py` | create | Parse/reuse/rebuild/prune JSON and text behavior. |
| `tests/integration/test_identity_drafts_cli.py` | modify | Full `vault ids` behavior and XDG-only drafts. |
| `tests/integration/test_source_import_cli.py` | modify | Dry-run, auto media, PDF refusal, no fetch. |
| `tests/fixtures/rich-vault/**` | create | Seed the bilingual fixture and malformed/identity/link cases in Task 22 before verifying the CLI; Task 24 adds acceptance and external goldens. |
| `tests/fixtures/rich-vault/.gitattributes` | create | `* -text` to preserve CRLF/binary fixture bytes. |
| `tests/fixtures/rich-vault-manifest.json` | create | Expected SHA-256/size for every fixture file. |
| `tests/fixtures/expected/v1-02/*.json` | create | Golden manifests outside the inventoried fixture. |
| `tests/integration/test_v1_02_acceptance.py` | create | Full acceptance matrix over the rich fixture. |
| `tests/integration/test_offline_demo.py` | create | Runs the offline demo script in a temp XDG environment. |
| `ci/check-v1-02.sh` | create | Read-only offline demonstration with before/after hashes. |
| `docs/adr/0007-vault-inventory-and-markdown-ir.md` | create | Decision record for the IR, identity, storage and boundaries. |
| `docs/markdown-ir.md` | create | Grammar/recognition rules, spans, coverage, limits, diagnostics. |
| `docs/architecture.md` | modify | Adapter layer, v1-02 modules, command flow, dependency graph status. |
| `docs/vault-format.md` | modify | Inventory rules, frontmatter subset, drafts, source staging. |
| `docs/threat-model.md` | modify | T1/T2/T8/T9/T12 evidence for v1-02. |
| `docs/development.md` | modify | New commands, fixtures, golden updates, cache/XDH paths, basetemp note. |
| `docs/dependencies.md` | modify | No new dependency; PDF/DOCX gate reference. |
| `.ai-factory/ARCHITECTURE.md`, `.ai-factory/DESCRIPTION.md` | modify | v1-02 module/command summary; keep AGENTS.md gap visible. |
| `README.md` | modify | Read-only quickstart and command list. |
| `tests/integration/test_docs_consistency.py` | create | Command/ADR/decision-line consistency checks. |

## Task 22: Complete the CLI surface and JSON schemas

### Intent

Make every v1-02 capability reachable from `kb`, with stable JSON, honest exit codes and
no absolute paths or source text in logs.

### Implementation Steps

1. Add subcommands to `src/knot_base/cli.py` (argparse nested under `vault`):
   - `kb vault parse --vault ABS --path REL [--json] [--verbose] [--require-tree]`
   - `kb vault structure --vault ABS [--json] [--verbose] [--rebuild] [--prune]`
   - `kb vault ids --vault ABS [--json] [--verbose] [--write-drafts]`
   - `kb source import --file ABS [--media-type auto|markdown|html|text|pdf|docx]
     [--original-name NAME] [--dry-run] [--json] [--verbose]`
    - Extend `kb vault inspect` with `--links` (asset/link summary).
    - Before CLI verification, seed the rich fixture specified in Task 24 step 1,
      including two same-basename notes in separate directories and an ambiguous link,
      unique valid identities for tree cases, and a separate duplicate-ID case. Include
      valid UUID frontmatter in `crlf.md` and place expected output outside the vault.
2. Shared helpers in `cli.py`:
   - `_resolve_root(args) -> Result[tuple[Path, XdgPaths, Settings]]` using
     `discover`/`load_settings`/`identify_vault`; require an absolute selected root.
   - `_public_diagnostics(bag)` returning `{code,severity,path,start_byte,end_byte}` and
     never a `subject_ref` that could contain source text (use a redaction allowlist).
   - `_json(payload)` with `sort_keys=True`, separators `(",", ":")` and a trailing
     newline; every payload has `schema_version: 1`, `ok`, `command` and `error`.
   - `_emit_verbose(sink, operation, ...)` using `command_started`/`command_finished`/
     `command_failed` only.
3. Command behavior:
    - Obtain concrete adapters only via `bootstrap.py`; share read-only inventory,
      validated parse metadata and vault-wide identity classification across commands.
    - `vault parse`: find the inventory entry; read with the guarded reader
      (`read_regular`, limit `MAX_NOTE_BYTES`); parse; use vault-wide identity status;
      build a tree only for a unique valid `NoteId`; JSON returns
     `{path, note_id, parser_version, blocks, headings, inline_refs, coverage,
      diagnostics, tree: {root_id, nodes, edges}|null}`. Project only kinds, safe IDs/hashes,
      ordinals and spans, omitting heading text, heading paths and requested destinations.
      `--require-tree` uses `IDENTITY_CONFLICT` for invalid or unverified ownership;
      empty content is a separate diagnostic and returns `UNAVAILABLE` when a tree is required.
    - `vault structure`: inventory → parsed metadata → identity report without drafts →
      links/assets → structural artifacts → verified generation; JSON returns counts
     `{notes, parsed, reused, failed, skipped, diagnostics, checkpoint}` plus
     `--verbose`-only per-note paths; `--rebuild` forces `full_rebuild=True`;
      `--prune` calls Task 21 within the publication lock and returns prune counts.
      Stable manifest digests are separate from run counters and checkpoints.
   - `vault ids`: identity report; default is a pure dry-run and writes nothing.
     `--write-drafts` persists the inert draft set under XDG data; JSON always returns
     findings, proposed draft count, `drafts_written`, `drafts_relative_dir` (relative to
     XDG data, never absolute) when written, and `no_apply: true`; exit `0` when the scan
     succeeds even with conflicts.
   - `source import`: resolve `--file` with an absolute path; read with a new
     `runtime/safe_read.read_selected_file(path, limit=MAX_SOURCE_BYTES)` that rejects
      symlinks at every component, special/multiply-linked files, and detects a changed
      read. `auto` selects a known media type by extension, then verifies against
      bytes; explicit types use the same validation. `--original-name` is optional
      display metadata, not a fallback for media detection or a store key.
      Validate/convert before staging; dry-run writes nothing. On the persisted path,
      stage the original and publish the source manifest. JSON returns source
      id/hash/media/size, import counts, coverage and manifest digest. Unqualified
      PDF/DOCX returns `UNAVAILABLE` (exit `3`) before staging in either mode.
4. Update `SAFE_OPERATIONS` with `vault_parse`, `vault_structure`, `vault_ids`,
   `source_import`. Keep error codes unchanged; use `IDENTITY_CONFLICT` only for the
   explicit `--require-tree` case.
5. Add tests:
    - `tests/integration/test_vault_structure_cli.py`: first run parses; second reuses
      with equal manifest digests and different run counters; `--rebuild` reparses
      with the same manifest digest; `--prune` counts; missing vault →
      `NOT_FOUND`; malformed path → `INVALID_ARGUMENT`.
    - `vault parse --require-tree` exits `4` when another note owns the same UUID or
      uniqueness cannot be verified. Without the flag, preserve the IR and return
      `tree: null` with a finding. Check public JSON for absence of heading/link text.
   - Update `test_vault_inspect_cli.py`: `--links` reports resolved/broken/ambiguous/orphan
     counts; no absolute path in stdout.
   - Update `test_identity_drafts_cli.py`: `vault ids` finds the legacy fixtures; the default writes
     nothing, `--write-drafts` writes under a temp XDG data root, and JSON has
     `no_apply: true`.
    - Update `test_source_import_cli.py`: compare dry-run and persisted validation and
      mapping with explicit and automatic media types; dry-run creates no staging file;
      normal import stages once and re-import is idempotent. Assert unqualified formats
      exit `3` with no files in either mode, and qualified formats follow Task 18's
      fidelity tests. HTML import drops script with a diagnostic; no socket call.
    - Task 24 tests the offline demo once the script is available.
   - Verbose stderr is one JSON object per line with allowlisted keys only; assert no
     source text/path substring.

### Required Interfaces and Contracts

- JSON is the automation contract; `schema_version: 1` and stable key names. Text output
  is for humans and may change only with docs updates.
- Public JSON/log output never includes absolute paths, source bytes, link targets or
   frontmatter values. Use explicit projections for relative paths, safe IDs/digests,
   structural kinds/spans, diagnostic codes and counts.
- `vault ids` is dry-run by default and writes drafts only with `--write-drafts`; drafts are never applied.
- `source import` reads only the explicitly selected regular file; no network.

### Requirement Evidence

- Original Request Required scope 1–9 and acceptance criteria 1–5; DL "functional, safe
  CLI" and "offline tests".
- `docs/threat-model.md` T9 (log/JSON leakage), T10 (no implicit network).

### Error Handling and Logging

- Reuse `cli.exit_code_for`: `INVALID_ARGUMENT`/`INVALID_CONFIG`/`UNSAFE_PATH` 2,
  `NOT_FOUND`/`UNAVAILABLE`/`APPROVAL_*` 3, `IDENTITY_CONFLICT`/`STALE_REVISION` 4,
  `IO_FAILURE`/`INTERNAL` 1.
- Errors are projected through `Error.to_public()`; no tracebacks.

### Tests

- `.venv/bin/python -m pytest -q tests/integration/test_vault_structure_cli.py tests/integration/test_source_import_cli.py tests/integration/test_identity_drafts_cli.py tests/integration/test_vault_inspect_cli.py`
- `.venv/bin/kb --help`

### Acceptance Criteria

- Every v1-02 capability is reachable, deterministic in JSON and leaves the vault
  untouched; refusals are explicit and exit codes match the documentation.

### Verification

- `.venv/bin/kb vault structure --vault "$PWD/tests/fixtures/rich-vault" --json`
- `.venv/bin/kb vault ids --vault "$PWD/tests/fixtures/rich-vault" --json`
- `.venv/bin/kb source import --file "$PWD/tests/fixtures/rich-vault/ru-en-rich.md" --media-type auto --dry-run --json`
- Expected: exit `0` for these valid inputs; no absolute path in stdout.

## Task 23: Update architecture docs ADRs and the threat model

### Intent

Leave a durable, accurate description of what v1-02 actually implements, its limits and
its downstream boundary so v1-03 can start without re-deriving decisions.

### Implementation Steps

1. Write `docs/adr/0007-vault-inventory-and-markdown-ir.md`:
   - Context: v1-01 contracts exist; v1-02 must inventory and parse without applying.
   - Decisions: stdlib-only Obsidian IR; bounded YAML subset with raw-span preservation;
     heading-derived `DocumentTree`; locator-based incremental matching with 70% fallback;
     manifest/tree separation (asset hashes in the manifest); derived-only XDG storage
     with one allowlisted writer; path-based link resolution with ambiguity; inert
     identity drafts; content-addressed source staging; conditional PDF/DOCX gate;
     roadmap-approved apply ownership in v1-05.
   - Rejected alternatives: PyYAML/markdown-it as required dependencies; a second AST/tree;
     mutating Markdown to normalize; storing indices in the vault; treating basenames as
     unique; auto-fixing UUIDs; using a SaaS parser; using Git as a cache cleaner.
   - Consequences: v1-03 owns graph/provenance and source-pipeline expansion; v1-04 owns
     retrieval/chunking; v1-05 owns reviewed application.
2. Write `docs/markdown-ir.md`:
   - IR schema, block recognition order, span/coverage definitions, frontmatter subset,
     heading/anchor rules, link/embed/citation forms, limits, diagnostic codes and
     examples from the rich fixture.
   - State the "no code/HTML/math link scanning" and "raw bytes are authority" rules.
3. Update `docs/architecture.md`:
   - add the adapter layer (`src/knot_base/adapters`), v1-02 domain/application modules,
     the derived-writer exception and the read-only command flow;
   - update the v1 dependency graph row for 02 with actual delivered contracts;
   - keep the v1-03+ graph as a proposal with the roadmap titles.
4. Update `docs/vault-format.md`:
   - inventory exclusions and `.obsidian`/`.knowledge` treatment;
   - frontmatter subset and identity draft location;
   - source staging under XDG and "original bytes are never rewritten".
5. Update `docs/threat-model.md`:
   - T1: YAML subset, no anchors/aliases/entities, HTML drop rules, bounded sizes;
   - T2: descriptor-relative walker, link target validation, symlink/special skips;
   - T8: read-only Git probes, dirty/stale handling, no reset/clean;
   - T9: allowlisted diagnostics, no source text/targets in logs;
   - T12: inventory/parse/source limits; link each row to the v1-02 test file.
6. Update `docs/development.md`: commands, fixture/golden workflow (`UPDATE_GOLDEN=1`),
   XDG cache/data layout, `--basetemp` note and the network-namespace caveat.
7. Update `docs/dependencies.md`: no new dependency; PDF/DOCX only after
   `docs/source-adapter-qualification.md` records `Decision: ADOPT`.
8. Update `.ai-factory/ARCHITECTURE.md` and `.ai-factory/DESCRIPTION.md` with the v1-02
   modules, commands and limits. Do not create `AGENTS.md` here; record the existing gap
   and route it to `/aif`/`/aif-docs` ownership.
9. Update `README.md` with the read-only quickstart and a warning that UUID drafts are
   proposals, not applied changes.
10. Add `tests/integration/test_docs_consistency.py`:
    - every v1-02 command in the CLI parser appears in `README.md` and
      `docs/development.md`;
    - ADR 0007 and `docs/source-adapter-qualification.md` each contain their required
      decision/ownership lines;
    - no doc claims v1-02 applies changes or enables network/SQLite;
    - relative links in the new docs resolve to existing files.

### Required Interfaces and Contracts

- Docs describe implemented behavior, not aspirations. Command names, paths, limits and
  exit codes must match code.
- The apply boundary is explicit: v1-02 produces findings/drafts only; v1-05 applies.
- No new dependency is claimed; the PDF/DOCX decision is visible.

### Requirement Evidence

- Original Request planning instructions (docs=yes; list scope/out-of-scope/risks);
  project "knowledge remains useful" and threat-model mapping requirements.

### Error Handling and Logging

- Documentation tests fail on stale command names/links; no runtime behavior changes.

### Tests

- `.venv/bin/python -m pytest -q tests/integration/test_docs_consistency.py`

### Acceptance Criteria

- ADR, IR doc, architecture, vault format, threat model and README agree with code and
  tests; the v1-03 boundary and v1-05 apply ownership are unambiguous.

### Verification

- `grep -R "vault structure\|vault ids\|source import" README.md docs/`
- `.venv/bin/python -m pytest -q tests/integration/test_docs_consistency.py`
- Expected: every command documented; no contradictory apply/network claims.

## Task 24: Add end-to-end acceptance tests and the offline demonstration

### Intent

Prove the whole v1-02 contract on a realistic bilingual vault, including byte preservation,
incremental behavior, identity drafts, security refusals and offline execution.

### Implementation Steps

1. Verify and extend the synthetic `tests/fixtures/rich-vault/` seeded in Task 22:
   - `ru-en-rich.md`: valid UUIDv4 frontmatter, title/aliases/tags in Russian+English,
     nested headings to level 4, a numeric table with alignment and escaped `\|`, a local
     image `![[assets/diagram.png]]`, a Mermaid fence, `$$` and inline formulas, fenced
     code containing fake links, a callout with a title, a footnote, citations, a block id,
     wikilinks to `ru-en-second.md#...`, a duplicate heading, a broken link and a
     case-mismatch link.
   - `ru-en-second.md`: valid UUID, links back with an anchor and `#^block`, a table and a
     quote.
    - `crlf.md`: CRLF line endings, unique valid UUID, a table and a formula;
      committed with `* -text`.
    - `north/Shared.md` and `south/Shared.md` with distinct UUIDs; `[[Shared]]` from
      the root article is ambiguous and `[[north/Shared]]` resolves explicitly.
   - `malformed/`: `bad-yaml.md` (anchor/alias/tag or duplicate `id`),
     `no-frontmatter.md`, `non-uuid.md`, `duplicate-a.md`/`duplicate-b.md` (same valid
     UUID), `deep-headings.md`, `oversized-line.md` (generated at test time, not committed).
   - `assets/diagram.png`: copy of the existing synthetic PNG, plus a text attachment and
     an orphan attachment.
   - `.gitattributes` with `* -text`; `tests/fixtures/rich-vault-manifest.json` with
     `sha256`/`size` for every file (including dot files/binary).
    - `tests/fixtures/expected/v1-02/{ru-en-rich,crlf}.manifest.json` golden
     artifacts; generated with `UPDATE_GOLDEN=1` and reviewed.
2. Add `tests/integration/test_v1_02_acceptance.py` covering:
   - inventory twice → identical payload, zero vault changes, expected counts/UTF-8/case;
   - parse `ru-en-rich` → every required block kind present, coverage 100%, table cell
     text and escaped pipes exact, formulas/code/Mermaid/callout/citation/image preserved;
   - tree invariants: every node has note id/span/hash; `children()`/`siblings()` correct;
     heading hierarchy matches the source;
   - links: anchored cross-note link resolves, image embed is owned, broken/case/ambiguous
     links reported;
   - identity: valid UUID unchanged; missing/non-UUID/duplicate findings; drafts are
     reviews-only and XDG-only;
   - path rename of `ru-en-rich.md` in a temp copy → same note id, same tree digest, all
     nodes unchanged;
    - same-size table-cell edit → unchanged sibling content is matched but old IDs
      are not reused when their root-derived IDs changed; unrelated notes still reuse;
    - image edit, newly resolved link and newly ambiguous shortest path invalidate the
      right reports without reparsing unchanged owner bytes;
   - concurrent modification → `STALE_REVISION` or fresh tree, never stale;
   - symlink/FIFO/traversal/link-target/hardlink cases from Phase 1 are exercised through
     the CLI;
    - PDF/DOCX behavior matches the qualification record; refusal never creates output;
   - socket spy monkeypatch and `unshare`-less local run prove no network attempt;
    - fixture hashes from `rich-vault-manifest.json` match before/after every operation;
      in an isolated temporary Git repo separately verify refs, status and index
      bytes/mtime before and after normal runs and failures.
    - Run `kb vault parse` and `kb vault inspect --links` on the existing
      `tests/fixtures/vault/Atlas.md` fixture through the normal CLI; assert exact
      table coverage, anchored links, image ownership and no false links from fences.
3. Create `ci/check-v1-02.sh`:
    - `set -euo pipefail`; accept `KB_PYTHON` (default `.venv/bin/python`) and
      invoke the CLI from that interpreter. Keep the qualified wheelhouse gate in
      `ci/check-linux.sh`.
   - create temp XDG dirs under `TMPDIR`; snapshot fixture hashes;
    - This script is smoke-only: it never invokes pytest, Ruff or mypy. Task 25
      invokes those separately so the test that launches this script cannot recurse.
    - run `kb vault inspect`, `vault structure` twice, `vault ids`, and
      `source import --dry-run`. For unqualified PDF verify exit `3` and no staged data;
      if PDF was admitted, use the qualified synthetic fixture and verify success.
   - compare fixture hashes before/after; fail on any difference;
    - Namespace qualification is caller-owned. Run under `unshare --user
      --map-root-user --net --` when requested and available; verify the namespace
      in the child before claiming isolation. Local smoke runs report isolation
      `NOT RUN`. Do not let the script relaunch itself.
   - print `v1-02 offline demonstration: OK`.
4. Add `tests/integration/test_offline_demo.py`:
   - run the script via `subprocess` with a temp XDG and `KB_PYTHON` set to the current
     interpreter; assert exit `0`, key summary lines and unchanged fixture hashes;
   - skip the script itself on non-Linux (repo is Linux-first) with an explicit reason.
5. Add a small `tools/fixture_manifest.py` (stdlib only) that prints the sha256/size
   JSON for a directory to stdout. Commit expected manifests outside the inventoried fixture.

### Required Interfaces and Contracts

- Fixtures are synthetic, redistributable and cover Russian+English, rich Markdown,
  malformed identity, ambiguity and CRLF/binary bytes.
- Golden files are deterministic; only `UPDATE_GOLDEN=1` rewrites them.
- The demo is read-only with respect to fixtures and the vault; XDG temp state only.
- Network isolation is claimed only when actually run in a namespace.

### Requirement Evidence

- Original Request Required scope 10, Additional acceptance checks, Acceptance criteria
  1–5; planning instruction "small offline demonstration".
- `docs/development.md` fixture/CI conventions.

### Error Handling and Logging

- Script fails closed on any fixture hash change or command failure; prints exact command
  and exit status, never source content or absolute user paths (temp paths are acceptable
  in test logs but not in public JSON).

### Tests

- `.venv/bin/python -m pytest -q tests/integration/test_v1_02_acceptance.py tests/integration/test_offline_demo.py`
- `bash ci/check-v1-02.sh`

### Acceptance Criteria

- The bilingual fixture satisfies every acceptance check; repeated/renamed/changed scans
  behave as specified; all refusals are explicit; the demo passes and proves no fixture
  mutation.

### Verification

- `.venv/bin/python -m pytest -q tests/integration/test_v1_02_acceptance.py`
- `bash ci/check-v1-02.sh`
- Expected: `v1-02 offline demonstration: OK`; fixture hashes unchanged.

## Task 25: Run final verification and record the v1-03 handoff

### Intent

Close the plan with real evidence, honest NOT RUN items and a clean downstream boundary.

### Implementation Steps

1. Run and record from the repository root:
   - `.venv/bin/python --version`
   - `TMPDIR=/tmp/opencode .venv/bin/python -m pytest -q --basetemp=/tmp/opencode/kb-v1-02`
   - `.venv/bin/python -m ruff check src tests tools`
   - `.venv/bin/python -m ruff format --check src tests tools`
   - `.venv/bin/python -m mypy`
   - `.venv/bin/python -m build --no-isolation --outdir /tmp/opencode/dist-v1-02`
   - `bash ci/check-v1-02.sh`
   - `.venv/bin/kb --help`, `kb version`, `kb doctor --json`,
     `kb vault inspect --json`, `kb vault structure --json`,
     `kb vault ids --json`
   - `git diff --check`, `git status --porcelain=v1`,
     `git symbolic-ref --short HEAD`
2. Run the dependency/installed gate only if an operator wheelhouse exists:
   `tools/check_dependencies.py --phase artifacts --platform linux-x86_64-cpython312 --wheelhouse "$KB_WHEELHOUSE"`.
   Otherwise record `NOT RUN` with the exact command; never PASS.
3. Update `.ai-factory/plans/v1-02-vault-source-ingestion/index.md`:
   - check only tasks with verified evidence;
   - add a `## Verification Evidence (2026-12-XX)` table with PASS/PARTIAL/NOT RUN per
     acceptance area;
   - keep the Phase 1 conditional gate result visible.
4. Update the v1-02 plan `## Definition of Done` evidence and the roadmap only if the
   owner explicitly asks; otherwise leave `v1-02` unchecked and report the evidence.
5. Write the v1-03 handoff:
   - next command: `/aif-plan v1-03-sources-and-parsing`;
   - hand off: source-store/import importer contracts, `MarkdownDocument`, `DocumentTree`
     and manifest, link/asset reports, identity drafts, cache keys/checkpoints, limits and
     the exact CLI commands;
   - explicitly exclude: typed cross-note graph/provenance, retrieval/chunking, compiler,
     apply/recovery, SQLite/FTS5, embeddings/LLM, Obsidian UI.
6. Confirm no branch/worktree/PR/push was created and no vault fixture byte changed.

### Required Interfaces and Contracts

- Evidence is exact: command + observed result. Failures or environment limits are
  reported, not hidden.
- The roadmap remains accurate: v1-02 is marked complete only if the owner accepts the
  evidence; this task does not self-approve release gates.
- The handoff names real files and contracts, not aspirations.

### Requirement Evidence

- Planning instruction "verification gates", v1-01 handoff pattern; project "main only"
  Git discipline.

### Error Handling and Logging

- A failing gate stops completion and is recorded as `FAIL`; missing environment
  prerequisites are `NOT RUN` with the exact command.

### Tests

No new product tests; this task runs the full suite and records results.

### Acceptance Criteria

- All local gates pass; qualified gates are PASS or NOT RUN with commands; the index
  reflects true completion; the v1-03 handoff is exact and scope-bounded.

### Verification

- Run every command above and paste the summary into the plan index.
- Expected: suite green, Ruff/mypy clean, demo OK, fixtures unchanged, `main` only.

## Phase Scope and Offline Demonstration

- **In scope:** CLI/JSON contracts, docs/ADR/threat-model updates, bilingual fixtures,
  end-to-end acceptance and the `ci/check-v1-02.sh` demo.
- **Out of scope:** new product behavior beyond Tasks 1–21, canonical apply, network
  providers, SQLite, UI.
- **Licensing:** verify no new dependency and that the PDF/DOCX decision line matches the
  dependency ledger; record the qualified gate as PASS or NOT RUN.
- **Small offline demonstration:** `bash ci/check-v1-02.sh` in a temp XDG environment; it
  runs the read-only commands, proves fixture hashes are unchanged and prints
  `v1-02 offline demonstration: OK`.

## Phase Performance and Security Boundaries

- CLI commands stream summaries and cap diagnostics; `--json` payloads are sorted and
  bounded, and no command prints source text, absolute paths, link targets or tracebacks.
- Acceptance fixtures are synthetic and bounded; the demo runs offline, hashes the
  fixture before/after, and never creates a branch, worktree, PR or push.
- Network isolation is claimed only when the namespace run actually occurs.

## Phase Risks and Mitigations

- Risk: CLI JSON leaks absolute paths or source text.
  Mitigation: explicit projection allowlist, no `Path`/target/text fields, tests assert
  the absence of `/home/` and known source strings.
- Risk: fixtures encode a private corpus or drift from the manifest.
  Mitigation: synthetic-only rule, committed manifest, hash guard and review requirement.
- Risk: docs claim network isolation or release qualification that was not run.
  Mitigation: explicit `NOT RUN` lines and a docs-consistency test.
- Risk: handoff duplicates v1-03 work (graph/provenance).
  Mitigation: explicit exclusion list and ownership table in ADR 0007.

## Phase Completion Checklist

- All v1-02 commands exist, are documented and have stable JSON.
- Bilingual acceptance and offline demo pass with zero fixture mutation.
- Docs/ADR/threat model match implemented behavior and limits.
- Final evidence is recorded; qualified gates are honest.
- `index.md` task checkboxes are updated immediately after verified completion.
