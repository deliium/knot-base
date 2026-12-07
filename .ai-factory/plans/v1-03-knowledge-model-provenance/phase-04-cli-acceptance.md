# Phase 4: Read-only CLI, portable fixtures and offline acceptance

Plan: [index.md](index.md)
Tasks: 7–8
Depends on: Phase 3 / Tasks 5–6 and Phase 2 / Tasks 3–4 (codec and pinned snapshot)

## Objective

Make validation, confirmed graph paths and provenance inspection demonstrable through `kb`; prove portability and unchanged vault bytes on Linux.

In scope: read-only CLI, fixture and offline acceptance, and documentation. Out of scope: apply, persistent import, network qualification without a provisioned wheelhouse, and a custom viewer.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/cli.py` | `build_parser`, `main`, `_run_source_import` | Existing argparse dispatch and stdout/stderr conventions |
| `src/knot_base/bootstrap.py` | `compose_inventory_provider`, `compose_note_reader`, `compose_parser` | Concrete read adapters are composed here |
| `ci/check-v1-02.sh` | fixture snapshot check, isolated XDG | Pattern for repeatable offline smoke demo |
| `tools/fixture_manifest.py` | deterministic manifest/check tool | Reuse for byte preservation |
| `docs/vault-format.md`, `README.md` | current format and CLI | Compatibility and project documentation surfaces |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/cli.py` | modify | Add read-only `knowledge` commands |
| `src/knot_base/bootstrap.py` | modify | Bind validated snapshot and in-memory graph read capabilities |
| `tests/integration/test_knowledge_cli.py` | create | CLI behavior and non-mutation |
| `tests/architecture/test_write_boundary.py`, `tests/architecture/test_retrieval_boundaries.py` | modify | Assert graph and codec cannot acquire writer/review/network capability |
| `tests/fixtures/knowledge-vault/`, `tests/fixtures/knowledge-vault-manifest.json` | create | Portable rich notes, typed JSON, original bytes and deterministic manifest |
| `tests/integration/test_knowledge_portability.py` | create | Clone/rebuild, migration-preview, Git conflicts and historical provenance |
| `ci/check-v1-03.sh` | create | Offline end-to-end demonstration |
| `docs/knowledge-model.md`, `docs/adr/0008-portable-knowledge-graph.md` | create | Exact format, contracts and architecture rationale |
| `docs/vault-format.md`, `docs/threat-model.md`, `docs/architecture.md`, `README.md` | modify | Mandatory `/aif-docs` checkpoint; compatibility, threat/authority and CLI docs |

## Task 7: Expose read-only knowledge commands

### Intent
Make the graph usable through normal CLI entry points while preserving existing commands and output conventions.

### Implementation Steps
1. Add `compose_knowledge_reader` in `bootstrap.py` as a read-only composition. Run validation, the selected use case (including any excerpt), and the final observation/root check in the same pinned session from Task 4; buffer the bounded result and emit only after the final check passes. Pass typed snapshot data into the graph, never the session or vault root. Reuse `_resolve_root` in `cli.py` for configured inventory exclusions and the absolute vault root. Add no settings, filesystem writes, provider dependencies or capability grants.
2. Register `kb knowledge` subcommands in `cli.py`. Each requires `--vault ABSOLUTE_PATH` and accepts `--json`; `path FROM_UUID TO_UUID` addresses note IDs, or `claim:<UUID>` for claim endpoints. `neighbors ENDPOINT` and `path` use repeatable `--type`, `--direction out|in|both`, `--as-of UTC`, `--observed-by UTC`, paired `--software`/`--software-version`, and `--max-depth`, `--max-nodes`, `--max-edges` (for `neighbors` effective depth is one). `resolve QUERY [--origin NOTE_UUID]` exposes deterministic resolution; require `--origin` for wikilinks and reject it for other input forms. `candidates ENDPOINT [--limit N] [--proposal-stdin]` returns inert candidates and evidence IDs. With the flag read exactly one UTF-8 JSON array of v2 relation envelopes, max 1 MiB and 50 items (strict codec limits still apply); without it never read stdin. `provenance EVIDENCE_UUID [--excerpt]` is the only command that displays raw inert source text. `lint` includes a metadata-only legacy migration preview. `export` emits the portable JSON envelope to stdout and `check-import` consumes exactly one bounded UTF-8 JSON envelope from stdin against `--vault`, without writing records or exporting binary attachments.
3. Emit a single versioned JSON result for commands with `--json` (and always for successful `export`) and use existing `Result` error mappings. Diagnostics include bounded stable codes and vault-relative locations for repair, but no URI, unexpected raw fields, paths outside the vault, rejected bytes or approval tokens. Permit canonical contents in explicit `export`; document that export contains sensitive vault data. Excerpt text is guarded, opt-in, and escaped as specified in Task 6. For `kb knowledge lint`, success is exit 0 with info/warnings; blocking lint or quarantined records returns 4 with the diagnostic report. Unknown endpoints/IDs or unavailable excerpts follow existing exit 3; supported no-path, budget and partial statuses are successful structured query results, not exceptions. Unknown argument syntax/invalid timestamps/caps use exit 2.

### Required Interfaces and Contracts
- Normal JSON envelope `{schema_version:1,ok:bool,result:object|null,error:Error|null}`; include `revision`, `partial` and stable command-specific state inside `result`. `export` uses the standalone Task 3 envelope; on failure emits standard error envelope, no partial export. Pre-render successful export under the size cap before writing; handle broken pipe with sanitized existing IO policy.
- Rebuild graph each command. `check-import` loads envelope records into an in-memory metadata view and checks the exact companion manifest against the destination vault's note and referenced asset/archive bytes. Do not merge with or compare against destination `.knowledge` records. Reject missing/extra note paths, silent companion omissions/extras, digest mismatches, or quarantined wire records before reporting success. Emit `state: "validated"`, counts, and `graph_digest`: SHA-256 of a deterministic serialization of sorted note IDs, typed edges, evidence bindings, temporal/status fields and relevant diagnostics (exclude host/root identity). Compare import and original snapshot digests in integration tests; test a destination without the original metadata as well as a full clone.

### Requirement Evidence
Original Request — Required scope 8–9, permissions, offline rules and Acceptance criteria. `docs/vault-format.md` — ownership. `README.md` — current CLI conventions. Index reconciliation covers explicit vs inferred, excerpt opt-in, report vs mutation and export validation.

### Error Handling and Logging
DEBUG `knowledge_command_completed` with command, counts, elapsed milliseconds and outcome; no vault paths, arguments, terminal payloads, claims, digests or snippets in logs. Route all untrusted bytes through safe reads and bounded decode; no writable-import option. TDD for stdin caps, unsafe user input and false approvals.

### Tests
`tests/integration/test_knowledge_cli.py`: sanitized JSON/exit outcomes including `found|no_path|budget_exhausted|incomplete_snapshot`, origin-aware/ambiguous link resolution, inert text with control escapes, valid and refused candidate stdin with no promotion, knowledge lint repairs, reimport with absent metadata and a changed companion hash, capped stdin, root swap before output, no socket/no DB and unchanged vault/XDG. Extend architecture tests without widening writer allowlists.

### Acceptance Criteria
Each command works from the package CLI and leaves vault/XDG contents unchanged; `kb doctor` still reports FTS5 `NOT_ADOPTED`.

### Verification
`.venv/bin/python -m pytest -q tests/integration/test_knowledge_cli.py tests/architecture/test_write_boundary.py tests/architecture/test_retrieval_boundaries.py` — commands and capability fences pass.

## Task 8: Prove clone portability and document the format

### Intent
Give implementers and users a readable sample with reproducible evidence and failure cases.

### Implementation Steps
1. Add `tests/fixtures/knowledge-vault/{Overview.md,Concept.md,Reference.md,Source.md,Trail.md,assets/specimen.png,.gitattributes}` and Phase 2 metadata directories. Use canonical UUIDv4 values below, YAML, ordered trail, wikilinks, a table, an image, fenced code, formula, callout and citation. Preserve raw originals under `.knowledge/originals/sha256/<digest>`; `.gitattributes` uses `* -text`. Use synthetic bytes only, fixture-manifest tool and real v1-02 `LineIndex`/tree hashes when freezing evidence. `Overview.md` begins exactly:

   ```yaml
   ---
   id: 20000000-0000-4000-8000-000000000001
   kb_schema: 2
   type: overview
   title: Measurement overview
   aliases:
     - Measurement atlas
   ---
   ```

   The remaining four note IDs end `0002`–`0005` in listed order; use `type: concept|reference|source|trail` respectively and titles matching their stems. Example trail line: `1. [[Concept]] — Read the measurement principle [evidence:30000000-0000-4000-8000-000000000001]`. Generate a supported reference table under `Reference.md`; include a `source:<exact-id>` locator for the archived text. Add conflicting time-conditioned claims and their `contradicts` edge, retained supersession and a pending candidate with exact byte evidence (pending in test-supplied inspection input or a separate intentionally linted fixture copy; keep the base specimen valid for export).
2. Use this exact field shape for a valid confirmed two-hop chain (`Overview`→`Concept`→`Reference`, each edge with its own matching decision). Derive decision digest from each edge and add exact attached evidence. Document provenance-event, transformation-map, source and decision examples in `docs/knowledge-model.md` with the exact fields in Phases 1–2.

   ```json
   {
     "schema_version": 2,
     "record_type": "relation",
     "record": {
       "id": "40000000-0000-4000-8000-000000000001",
       "source": {"kind": "note", "id": "20000000-0000-4000-8000-000000000001"},
       "target": {"kind": "note", "id": "20000000-0000-4000-8000-000000000002"},
       "kind": "references",
       "status": "verified",
       "epistemic_status": "asserted",
       "evidence_ids": ["30000000-0000-4000-8000-000000000001"],
       "temporal": {
         "observed_at": "2026-12-07T00:00:00Z",
         "valid_from": null, "valid_until": null, "software": null, "version": null
       },
       "publication": {"state": "accepted", "decision_id": "50000000-0000-4000-8000-000000000001"}
     }
   }
   ```

3. `tests/integration/test_knowledge_portability.py`: create only disposable synthetic Git repositories with their initial `main`, use a single fixture commit and `git clone --local --no-hardlinks` into another temp directory. No project branch/worktree changes and no push. Verify matching graph and temporal context with empty independent XDG dirs; run the existing `application/structure.py:scan_structure` rebuild in separate scratch cache roots and compare note IDs, tree digests and locators across clones. Export on the original, reimport against the full clone and against a scratch companion-only copy without `.knowledge` records (retain `.knowledge/originals`). Assert graph digest and typed provenance parity and byte-identical pre/post copies. Simulate independent records and same-record edits using three temp versions and `git merge-file -p`; conflict markers and a clean merge changing an accepted claim under its existing UUID with a new valid claim decision must not keep the stale relation confirmed. Exercise v1→v2 preview using the existing v1 fixture; verify originals, locator mappings and unrecognized fields retained. Exercise rename, duplicate UUID, identical heading names, stale tree changes, cited image removal and unsupported verification.
4. At the mandatory `/aif-docs` checkpoint document both formats, historical/current evidence, scope of decision trust, consumer APIs and no unreviewed write path. Document the ownership reconciliation and deferred SQL/FTS5 shape, licensing and bounded offline behavior. Do not mark predecessor or roadmap status as part of implementation.
5. Add `ci/check-v1-03.sh` based on `ci/check-v1-02.sh`: `mktemp -d` scratch, four isolated XDG dirs, guarded CLI calls, SHA-256 inventory before/after, no network, cleanup only its own temp directory. Parse stdout with the qualified Python stdlib JSON reader: assert `found` with the two expected relation IDs in order; reverse query yields `no_path` and no steps; `--max-depth 1` on the forward query yields `budget_exhausted`; explicit provenance returns the fixture's exact excerpt and evidence ID; export→check-import yields `validated`; legacy lint on `tests/fixtures/vault` contains `legacy_record_needs_review`. Fail on wrong values even if every CLI invocation exits 0. Keep clone and conflict simulation in the integration test.

### Required Interfaces and Contracts
- Demo command: `bash ci/check-v1-03.sh`; expected last line `v1-03 offline demonstration: OK`. A manual Obsidian-independent check opens the fixture Markdown and confirms tables/formulas/images/trails remain ordinary readable content without the runtime.
- Project-wide release commands remain the recorded preflight commands. No new dependency: review `pyproject.toml`, `requirements/` and imports in the eventual diff. If a future alternative is proposed, it requires exact transitive OSI/SPDX, maintenance and compatibility review plus wheelhouse/hash/SBOM evidence before adoption; this task has no such adoption.

### Requirement Evidence
Original Request — Required scope 10, all Acceptance criteria, preservation and Linux constraints. `docs/vault-format.md` — byte fixture and canonical metadata policy. Reconciliation matrix covers clone, merge, reimport and stale-anchor tests.

### Error Handling and Logging
Demo exits nonzero on wrong graph result, fixture mutation, unhandled lint or reimport mismatch. Test failures report synthetic IDs only; CLI DEBUG/WARN remain structured/redacted. Qualified gates report `NOT RUN` until evidenced.

### Tests
Portability cases above plus full local suite. Review absence of SQLite/provider imports and resource checks: max 25,000 metadata records; bounded graph expansions and output. Exercise scale with synthetic high-fanout graph using counter assertions, not wall-clock thresholds.

### Acceptance Criteria
Clone and offline rebuild maintain confirmed edges, exact note UUIDs, dates/status and provenance, and v1 migration/merge diagnostics preserve originals without applying repairs.

### Verification
```bash
.venv/bin/python -m pytest -q tests/integration/test_knowledge_portability.py
bash ci/check-v1-02.sh
bash ci/check-v1-03.sh
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check src tests tools
.venv/bin/python -m ruff format --check src tests tools
.venv/bin/python -m mypy
git symbolic-ref --short HEAD
git diff --check
```
Expected: both demonstrations, full local quality gates and unchanged fixture byte manifests pass; `main` is printed. Record qualified results separately.

## Phase Risks and Mitigations
- Hidden dependence on live SQLite, caches or network: fresh XDG and local clone, guarded reads, no DB opens or fetching.
- User mistakenly reads JSON claims as authenticated approvals: explicit trust level/excerpt boundary, documentation and negative tests.
- Fixture or demo leaks data: synthetic-only corpus, opt-in excerpt, stderr redaction, no runtime files committed.

## Phase Completion Checklist
- Run Task 7 and Task 8 commands and the mandatory `/aif-docs` checkpoint; verify the release gaps are accurately described.
- Confirm the offline demo and full end-to-end clone/merge tests preserve vault bytes.
- Update Tasks 7–8 in `index.md` only after verification; keep commits local on `main`.
