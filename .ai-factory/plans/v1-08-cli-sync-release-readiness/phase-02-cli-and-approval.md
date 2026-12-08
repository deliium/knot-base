# Phase 2: CLI and approval

Plan: [index.md](index.md)  
Tasks: 4–6  
Depends on: Phase 1 / Tasks 1–3.

## Objective

Expose a coherent command surface on existing services and qualify the local authoring flow without adding a second writer.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/cli.py` | `build_parser`, `_dispatch`, `_resolve_root`, `_review_baseline`, `_live_session_for`, `_run_proposals_stage`, `_run_proposals_apply` | Actual parser is authoritative; legacy top-level `apply` is currently a stub. The generic baseline uses path-derived compatibility values, and the live session copies expected proposal fields. |
| `src/knot_base/application/{identity_plan,proposal_intake,proposal_validation,review_workflow}.py` | `publish_identity_drafts`, `load_review_origin`, `_identity_input`, `validate_proposal`, `record_approval`, `build_apply_request` | Reuse XDG drafts and sole canonical approval chain; verify live revision rather than echoing expected values. |
| `src/knot_base/application/{compiler,compiler_cache,compiler_draft}.py` | `CompilerService`, `allocate_note_id`, `stage_compilation`, `load_compiler_draft` | Checkout-local stable slots, immutable envelopes, automatic checkpoints. |
| `src/knot_base/domain/{provenance,knowledge_codec,changes}.py`, `src/knot_base/application/knowledge_snapshot.py` | `TransformationMap`, `ProvenanceEvent`, evidence anchors, `PublishMetadata` | Existing typed route for recording and reading approved input/output evidence across devices. |
| `tests/integration/{test_compiler_cli,test_apply_recovery,test_identity_drafts_cli,test_proposals_cli}.py`, `tools/pty_review.py` | Rich fixture, subprocess barriers and actual terminal confirmation | Existing tests and synthetic vaults support end-to-end assertions. |

## Files to Change

| Path | Action | Responsibility |
|---|---|---|
| `src/knot_base/cli.py`, `bootstrap.py`, `runtime/settings.py`, `runtime/paths.py` | Modify | Route compatibility and local setup through existing settings, composition and isolation guards. |
| `src/knot_base/application/{identity_plan,proposal_intake,proposal_validation,review_workflow}.py`, `domain/identity_report.py` | Modify | Bind drafts and reviewed operations to independently observed current state; preserve fail-closed replay semantics. |
| `src/knot_base/application/compiler.py`, `compiler_cache.py`, `compiler_draft.py`, `compiler_retrieval.py` | Modify | Gate checkpoint reuse and enforce observable idempotence, using existing rendering/lineage. |
| `tests/integration/test_cli_v1.py`, `tests/integration/test_cli_workflow.py` | Create | Stable UX and installed rich-vault workflow. |
| `tests/integration/{test_apply_recovery,test_identity_drafts_cli,test_proposals_cli}.py`, `tests/unit/test_proposal_intake.py`, `tests/unit/test_compiler_pipeline.py` | Modify | Stale input, interruption and read-only/refusal regressions. |

## Task 4: Consolidate the command surface

### Intent
Give users one documented journey without losing existing entry points or changing their payload semantics silently.

### Implementation Steps
1. Register `init`, `vault scan` (same handler as `inspect`), `vault migrate-ids --dry-run` (report, no XDG write), `source ingest` (alias of `import`), `review` (read-only equivalent of `proposals show`), and `lint` (alias of `knowledge lint`). Plan Phase 3 `index refresh`; Phase 4 `cache status|populate|gc` and `sync verify`. Keep `version`, `doctor`, `vault inspect|parse|structure|ids`, `source import`, `compile preview|stage|show`, `proposals stage|list|show|diff|approve|reject|apply`, `recover`, `eval run|report|compare`, and `graph path`. Route legacy top-level `apply` through exactly the same parser/handler as `proposals apply` requiring the full selector and fresh TTY. Never turn bare `compile` into an implicit stage/apply.
2. `kb init --vault ABS [--dry-run] [--json]` selects an existing guarded Git/Obsidian vault, no `.obsidian` dir required. Validate actual Git root and XDG disjointness; preview creates nothing. Execute writes only app config in XDG using existing settings codec and a narrowly scoped atomic no-clobber publication; re-init same selection is no-op, different selection refuses with configuration guidance. No `.knowledge/`, `.git`, vault or branch initialization.
3. Standardize leaf flags where meaningful: `--vault` for vault operations (explicit absolute or settings), `--json` versioned projection, `--dry-run` only for init, migration report, source ingest and GC; `compile preview` is the dry-run equivalent. `--offline` and `--no-llm` for compile preview/stage force offline provider and reject an explicit remote or consent conflict before composition. The local read/eval flows are inherently offline; do not add inert aliases. Add optional `--max-cost 0` as explicit zero-external-spend policy; reject positive budgets with actionable `UNAVAILABLE` until an admitted adapter can price/enforce a ceiling before sending. Preserve existing per-request consent for experimental network stage when no offline switch is set.
4. Keep v1 minimum review flow complete. Implement deterministic bounded proposal list pagination with opaque versioned cursor over existing sorted stable `(proposal id, version)` ordering and a worklist digest; malformed input is `INVALID_ARGUMENT`, stale cursor requests restart; `--operation` filters by existing operation ID in show/diff or returns not found. Show section data in text too. Reject an unsupported show/diff cursor explicitly rather than ignoring it. Treat legacy `--resume` as a documented no-op alias for automatic valid reuse. Enforce mutually exclusive origin selector combinations before intake. Require the digest for reject too; only reject consumes reason/exclusions, with explicit errors for wrong verbs (no silent masking). Mark operator manifest, network, real dense runs and release-profile-specific diagnostics experimental.

### Required Interfaces and Contracts
Reuse existing JSON success/error schema per command; new outputs add `schema_version: 1`, stable codes and discriminated status. Keep legacy aliases and fields; add fields only, or document explicit validation tightening of previously ignored/unsafe selectors. Exit 2 for usage, 1 for refused/operational errors, and 0 for successful explicit `draft|no_changes|blocked` projections where that is already the compile contract; consumers inspect status. `eval report` keeps `--format json`.

### Requirement Evidence
Original Request Required 1/3/6 and HHKR 4/5; current parser and `runtime/settings.py`. Test legacy/new pairs, defaults/explicit conflicts, malformed selectors and absence of output side effects on errors.

### Error Handling and Logging
`DEBUG` route/event names and policy booleans, `INFO` safe result counts, `WARN` refusal code/action. Stdout contains user-requested view; stderr logs never include Markdown, prompts, diffs, costs supplied as raw text, absolute paths or secrets.

### Tests
`tests/integration/test_cli_v1.py`: help command/flag matrix, aliases, init dry-run/no-clobber and unsafe roots, offline conflicts, JSON compatibility, unsupported cost; extend proposal CLI tests for stable pages, invalid/stale cursors, matched operation and visible review sections.

### Acceptance Criteria
Required vocabulary is discoverable with accurate help; offline journey has no dependency on flags that do nothing; legacy live routes still work.

### Verification
`.venv/bin/python -m pytest -q tests/integration/test_cli_v1.py tests/integration/test_proposals_cli.py`; `kb compile --help` advertises preview/stage/show and no implicit write.

## Task 5: Qualify live approval and migration bindings

### Intent
Prove same-HEAD drift, stale drafts and foreign checkout approvals fail before the writer.

### Implementation Steps
1. Write refusal regressions first. Use one origin-aware baseline calculation at intake, subset review, and final apply; never seed observed values from the proposal. For `compiler`, use the pinned knowledge and active compiler-policy projections, `inventory_paths_digest`, and the current compatible index generation; refuse missing, stale or unavailable evidence. For `identity`, independently recompute the serialized draft-set inventory binding using the identity scanner's own digest (not the generic path digest), along with its checkout/HEAD; re-read target hashes before splicing. For `operator`, retain the independently recomputed path/review-policy compatibility baseline and verify affected note/asset preimages; its path digest is not content identity and its compatibility generation is not FTS5 readiness. Neither non-compiler origin requires an installed index. If an old artifact cannot supply its required bindings, require restaging.
   Final observation runs inside `_run_proposals_apply`'s already-held exclusive vault lease and before the `APPLYING` transition and canonical writer call. Pass the existing lease/root descriptor into the guarded read path rather than acquiring another vault lease. Recheck required origins and observed file preimages through the existing validator/applier; return stale/unavailable before a writable transition. Bind diagnostics separately from permit minting.
2. Keep `vault ids --write-drafts` as the explicit XDG generation action. Namespace identity draft sets under stable checkout fingerprint and current inventory + observed HEAD digest; load-before-allocate and publish atomically under a draft-set lock. Repeated identical scans reuse candidate UUIDv4s; verify draft set source HEAD/checkouts and source inventory at intake before splicing. Old unbound or cross-checkout sets remain inspectable where already supported but must be regenerated to become reviewable. Candidate keep-owner policy remains deterministic; malformed or ambiguous records stay inert with manual review.
3. Guard absolute operator manifest reads via existing safe absolute-file facilities (regular, bounded bytes, no symlink, hard-link, special file or mutation across read). The validator and TTY continue to require exact proposal ID, version, digest, scope and fresh approvals, not a network/model signal. Recovery is only `kb recover` with existing rollback/finalize confirmation; no direct migration/write entry.

### Required Interfaces and Contracts
Proposal remains immutable; live session values originate from independent guarded observation. Preserve `ReviewedChangeSet` and journal schemas, with identity XDG schema revision only if namespace binding requires it; reject legacy intake that cannot prove bindings. Any losslessness/integrity/rollback failure goes back to v1-06; do not disable a check to make tests pass.

### Requirement Evidence
Original Request UUID, Approval, Required 2/5/6; `docs/approval-and-recovery.md` and v1-05→06 handoff. Test equal preimages but changed policy, inventory, generation, HEAD; separately prove expected stale rejection and canonical byte equality.

### Error Handling and Logging
`DEBUG` origin and stage, `WARN` stale, unsafe or recovery-required code, `ERROR` incomplete recovery. Logs never include digests of private inputs, permit/action secrets, paths or bytes.

### Tests
`tests/integration/test_identity_drafts_cli.py`: committed legacy fixtures, report no writes, repeats bind same candidates, HEAD drift and foreign clone refusal; `tests/unit/test_proposal_intake.py` safe-file negatives. Extend `tests/integration/test_apply_recovery.py` with same-HEAD compiler policy/inventory/asset/generation drift, successful non-compiler review with no index, drift after confirmation but before the final observation, foreign checkout, wrong-digest reject and MOVE/ARCHIVE crash restoration. Assert each drift refusal leaves the review out of `APPLYING`, no transaction marker and no canonical changes. File open/create operations stay bounded by existing limits.

### Acceptance Criteria
No rejected path obtains a usable permit or canonical mutation. A valid explicit legacy migration can be staged, reviewed and applied preserving non-ID bytes.

### Verification
`.venv/bin/python -m pytest -q tests/integration/test_identity_drafts_cli.py tests/unit/test_proposal_intake.py tests/integration/test_apply_recovery.py tests/architecture`; `bash ci/check-v1-06.sh`.

## Task 6: Prove the rich article workflow and repeat behavior

### Intent
Produce a human-reviewable split of a real tracked synthetic article and qualify interruption behavior using existing compiler mechanisms.

### Implementation Steps
1. Use `tests/fixtures/compiler-vault/atlas.md`, its peer concept and diagram; follow existing compiler policy to select at least two meaningful protected section groups into drafts while keeping lineage and root namespace. If fixture policy needs scoped settings, add them only to the synthetic scenario copy via its setup. Do not create a note for every heading. Stage through existing compiler, inspect proposed hierarchy/coverage/assets/links and exact diff, then stage reviewed intake. Use `tools/pty_review.py` only in tests; docs show interactive human TTY.
2. In `CompilerService`, validate retrieval readiness before checkpoint reuse; only save successful evidence decisions, including legitimate ready abstention; never cache transient missing, stale or busy index as no-evidence. Version local checkpoint namespace/codec so old entries are ignored; preserve immutable draft and approval versions. Rerun after rebuild and prove same expected generation does not preserve transient decisions.
3. Define repeat proof independently of an XDG draft: use the existing typed `.knowledge/` evidence anchors, `TransformationMap`, and a matching approved decision/provenance event, projected from the validated lineage through existing reviewed `PublishMetadata` operations in the same ChangeSet if the current compile/apply path omits them. Match source identity and content hash, verify retained preimage in the archive when the source note was rewritten, and resolve every claimed output by UUID and verified current evidence span/hash plus bound asset hashes. Suppress a CREATE only when that logical output has one valid match; produce `no_changes` only when the entire requested materialization is proven. A changed source or policy goes through normal compilation; missing, ambiguous or changed destination evidence yields an explicit review issue for the affected slot and no automatic duplicate. For legacy vaults with no matching record, absence is not evidence of prior apply; normal new compilation still works, but a known path/UUID collision or unresolved prior materialization blocks that slot for review. Never infer success from filenames, XDG state, or presence of an archive alone. Independently repeated stage on the frozen pre-apply input still reuses digest/version.
4. Drive import and compiler termination/retry at existing local publication boundaries; assert incomplete artifacts cannot become draft authority; prior published artifacts remain usable. Run journal crash/recovery cases from Task 5. Search/reindex parity is Phase 3; integration test gains the `refresh` invocation in Task 9.

### Required Interfaces and Contracts
Approval binds precise proposal digest and revision; copy protected blocks byte-for-byte or retain mapped original/archive with explicit unresolved items blocking apply. UUIDv4 allocation is stable by logical slot locally; approved UUIDs travel only in Git content; no cross-clone preapproval. Human readability and substantive editorial completeness remain human reviewed.

### Requirement Evidence
Original Request HHKR 1, Required 2/6 and Additional acceptance; `docs/compiler.md`; current Atlas fixture and predecessor checks.

### Error Handling and Logging
`DEBUG` checkpoint accepted/rejected reason enum; `INFO` protected/unresolved/group counts; `WARN` stale/archival mismatch. Bound resources by existing compiler limits; logs do not include titles, values, slices or diffs.

### Tests
`tests/integration/test_cli_workflow.py`: import interruption, fresh XDG, rich split/preserve/review/apply/retry, exact retained inputs and UUIDs; repeat from the committed applied vault with empty XDG after rebuilding the index, including a previously materialized external source re-ingested by hash. Verify no `Create` or canonical writes on the exact repeat. `tests/unit/test_compiler_pipeline.py`: stale→current at unchanged expected generation; missing/ambiguous proof, changed destination and real input changes remain distinct. Include malformed note/refusal and explicit non-approval scenarios.

### Acceptance Criteria
Two meaningful drafts and their relationships are readable; tables, embeds/images, formulas, code, diagram, numeric values and source/citation context remain recoverable; repeat does not add duplicate notes; interrupted results cannot bypass review.

### Verification
`.venv/bin/python -m pytest -q tests/integration/test_cli_workflow.py tests/unit/test_compiler_pipeline.py`; `bash ci/check-v1-05.sh`.

## Phase Risks and Mitigations
- CLI convenience could broaden privilege: route to existing use cases, use TDD for bindings and refusal cases, preserve Linux descriptor-relative guards and keep logs redacted. No new dependencies or license assumptions.
- Scope is CLI orchestration, verified binding and deterministic repeat; no new parser, approval engine, rich editor or model. Demo: disposable Atlas scan→stage→review→apply; run twice and inspect child notes in plain Markdown.

## Phase Completion Checklist
- Required regression and preservation gates pass before incremental and two-clone tests are relied on.
- Update manifest after verification.
