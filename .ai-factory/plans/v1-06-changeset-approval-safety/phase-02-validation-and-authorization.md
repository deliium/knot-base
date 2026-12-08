# Phase 2: Validation and authorization

Plan: [index.md](index.md)  
Tasks: 4–6  
Depends on: Phase 1 / Tasks 1–3

## Objective

Prove the expected effects against a coherent vault, produce a complete human review, and obtain action-specific approval without granting analysis code authority.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/application/compiler_snapshot.py`, `compiler_lineage.py` | `freeze_inputs`, element/asset enumeration and coverage validation | Reuse exact byte spans without rerunning planning or inference |
| `src/knot_base/application/retrieval_snapshot.py`, `knowledge_snapshot.py`, `links_report.py` | `build_retrieval_snapshot`, `load_knowledge_snapshot`, link/asset resolution | Same generation derivation and read/virtual overlay checks |
| `src/knot_base/domain/knowledge_codec.py` | `decode_record`, conflict-marker checks | Existing safe metadata and evidence schema |
| `src/knot_base/application/workflow.py`, `src/knot_base/ports.py` | `apply_reviewed`, `ReviewGateway`, `PermitVerifier`, `ChangeApplier` | Foundation path is tested with fakes; do not reuse its inner/external revision equality for compiler intake |
| `docs/adr/0003-approval-and-recovery.md` | Decision / Rejected alternatives | Permit lives in process only; replay may return a verified receipt |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/application/proposal_validation.py`, `proposal_review.py` | Create | Live/virtual checks, inert review and immutable selection |
| `src/knot_base/domain/reviewed_changes.py`, `src/knot_base/domain/changes.py`, `src/knot_base/ports.py` | Modify | Reviewed digest binding; typed review/apply/recovery entry points while retaining v1 behavior |
| `src/knot_base/adapters/review_state.py`, `terminal_review.py`, `src/knot_base/application/review_workflow.py` | Create | Owner-only audit/intents, trusted terminal prompt, in-process grant and state transitions |
| `tests/unit/test_proposal_validation.py`, `test_proposal_review.py`, `test_review_authority.py`; `tests/property/test_review_validation.py`; `tests/fakes.py` | Create/modify | Deterministic proof/refusal tests and additive protocol fakes |

## Task 4: Validate the live vault and projected result

### Intent

Catch stale review evidence and unsafe or lossy final effects before approval, and invoke the same validation under the writer lock before mutation.

### Implementation Steps

1. Define the read-session contract with injected ports for tests. In production, acquire or borrow the caller's vault lease and validate strict Git observation before projecting inventory; the lease owner handles release, and borrowed sessions never acquire it again. Use `FileSystemVaultInventoryProvider.scan_fd()` with the lease FD and its existing byte reservation hook; bind checkout identity from that descriptor. Pass the vetted Git observation into the v1-03/v1-04 projection without invoking the legacy Git probe. Recompute rules/policy digests, revision and generation. For compiler inputs recompute the v1-05 snapshot key from the immutable recipe, re-read the source and all relevant asset/original bytes and compare hashes. Ignore derived cache-only replacement of the same generation; never require a fresh index build to validate.
2. Verify each guarded preimage/UUID, destination absence, planned directory and case/Unicode NFC-casefold collision on siblings, including untracked and excluded names by descriptor enumeration. Refuse symlinks, multiply linked/special files, cross-device paths, disallowed runtime/Git/Obsidian configuration paths and active conflict markers. Stage or read exact postimage bytes and rebuild only affected trees with the existing parser; compare versions, expected structure, UUIDs, source and final inventory. Use complete vault identity census; reject duplicate/missing/invalid IDs generally, except the exact covered migration preimages, with no remaining identity errors afterward. Preserve unrelated frontmatter, aliases and literal bytes outside approved spans; reject implicit rewrites.
3. Re-enumerate the immutable source block/inline universe independently of reported counters using v1-05 shared element code (extract a pure read-only function only if it is private). Check one accounted disposition per required element, source/destination span containment and both slice digests, plus exact originals and archived bytes. Protected kinds include tables/numbers/images/math/code/diagrams/citations/footnotes; links, backlinks and evidence references are checked separately against the v1-02 resolver and v1-03 validation over a virtual overlay using unchanged inventory and changed files. Use affected incoming/outgoing links and unchanged paths needed for their resolution; no guessed relocation. Previously broken unrelated links remain warnings if unchanged; new broken/ambiguous links from reviewed changes block, except explicit link removal backed by a named omission. Never allow a dangling attachment in any retained output. Raw missing/unaccounted elements or producer `blocked` reports are non-overridable. Only an explicit per-element `omitted_with_reason` with proven original retention becomes eligible for human acknowledgement.
4. Refuse control envelopes, unexpected commands/tools/destinations, disallowed secret files and credential-bearing metadata/URLs per closed schema; permit literal command-like words in preserved evidence with inert rendering, never evaluation. For canonical typed records apply v1-03 `decode_record`/encoding and subject/evidence digests; refuse mismatched target and quarantined records. Known sensitive-output policy findings are blocking; explicitly label the limits of heuristic content classification.

### Required Interfaces and Contracts

- `validate_proposal(change, read_session) -> Result[ValidatedReview]`; returns original digest, live bindings, exact effects, independently verified risks/required acknowledgements and `ValidationIssue` codes. No canonical write handle. Changes to parser/rules, required dependency, checkout or Git HEAD are stale; malformed output stays invalid, not stale.
- `build_retrieval_snapshot` is a read projection here. Read locks and exclusion of transaction scratch come from Task 8/11, not from provider-specific code.

### Requirement Evidence

Original Request HHKR 1–6 and required scope 3–4/7; v1-02 and v1-03 handoffs; v1-05 lineage/handoff; reconciliation R2–R7 and R11.

### Error Handling and Logging

Return fixed codes `STALE_REVISION`, `IDENTITY_CONFLICT`, `DESTINATION_CONFLICT`, `COVERAGE_BLOCKED`, `POLICY_DENIED`, `UNSAFE_PATH` or `REVIEW_LIMIT`; refuse incomplete inventories/ambiguous resolution. DEBUG snapshot/phase/counts, WARN codes and opaque IDs. No asset name, injected content, YAML, raw paths or values in logs.

### Tests

For actual Atlas rich input compare tables, numeric tokens, math, diagram, attachment, source and backlink coverage; property-test omitted/overlapping/invalid UTF-8 byte spans and output path choices. Check changed attachment, replaced original, deleted source, duplicated UUID, canonical aliases/anchors, malicious command fields, crafted conflict markers, unchanged old warning, case-equivalent on Linux and attachments outside scope. Assert no writes.

### Acceptance Criteria

The same bound validation gives identical results on unchanged bytes and blocks each drift before effects. Every surviving link/asset and covered source block has independently checked evidence or an explicit permitted omission.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_proposal_validation.py tests/property/test_review_validation.py`; `PATH="$PWD/.venv/bin:$PATH" bash ci/check-v1-03.sh`; expect all checks passing without a provider.

## Task 5: Render the exact review and allow explicit subsets

### Intent

Make exact operations and preservation risks readable without accidentally changing the approved content or displaying active source material.

### Implementation Steps

1. `proposal_review.py` builds `ReviewProjection(schema_version, proposal_version, review_digest, checkout_ref, git_head, base_revision, effects, coverage, risks, acknowledgements, safe_inference_summary)`. Include overview/new-note list, per-operation kind/UUID and target, before/after headings/blocks, attachment and originals inventory, source-to-output rows, alias/anchor/backlink migrations, broken-link warnings, inference level/model family if safe, and numeric token/budget fields or explicit `unavailable`. Default list/meta output is compact; detailed display explicitly shows relative paths and allowlisted risk summaries.
2. Generate unified Markdown diff with stdlib `difflib`, preserve spacing, CRLF and missing final newline via explicit markers or lossless metadata, use neutral local relative labels and safe escaping when rendered to terminal (no ANSI/terminal control sequences from input). Never launch an external diff helper, renderer, browser, shell or pager. Binary attachments and originals use hash/size summaries. Bound explicit diff output (e.g. 1 MiB per request); paginate by operation with stable cursors and exact digest. No unstated truncation can qualify a batch as reviewed.
3. Rejection of an entire revision stores a local reason. For a subset, revalidate remaining effects against the same live baseline and persist the immutable child first. Under the Task 6 exclusive transition, compare the selected parent revision, digest and state; one durable head update both rejects the parent and selects the previously staged child as `DRAFT`. Never expose an unpublished child through `list` or authority lookup. Invalid/empty subsets, stale parents or `APPLYING`/terminal parents cannot publish a child. No approval inheritance, implicit removal of dependent changes or splitting of a UUID group. A separate follow-up typed proposal may contain a rejected relation/merge `Decision` or supported `Policy` record; publish only through normal approved `PUBLISH_METADATA`.

### Required Interfaces and Contracts

- `project_review(validated, ...) -> Result[ReviewProjection]`; `select_subset(version, excluded_ids) -> Result[ProposalVersion]`. Approval binds ordered ops, projection digest/version and full high-risk acknowledgement list.
- `show`/`diff` never change lifecycle. Stale historical views use the independently verified immutable data available and mark original diff unavailable rather than using current bytes as the old revision. Avoid preimage duplication unless needed by the bounded review/journal store.

### Requirement Evidence

Original Request HHKR 7 and required scope 2/7/8, v1-03 codec and v1-05 handoff review content; R3/R4/R6/R7/R9.

### Error Handling and Logging

Refuse `INVALID_ARGUMENT`, `REVIEW_LIMIT`, `COVERAGE_BLOCKED` or `STALE_REVISION`; never put diff, reason, model output or path in stderr telemetry. DEBUG counts, WARN stable decisions/codes.

### Tests

Verify Atlas unified diff and unchanged source bytes, headings/new-note and asset summaries, binary size/hash, page chaining and truncation refusal; malicious terminal escape, subset with orphaned link/migration member, separate rejected relation follow-up rejected or applied independently, explicit no-LLM display.

### Acceptance Criteria

Users can inspect the full exact selection and see what remains unresolved. Every accepted subset has its own digest and approval; the original remains immutable.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_proposal_review.py`; expect deterministic output and zero canonical changes.

## Task 6: Isolate human authority and audit transitions

### Intent

Store review intent across CLI invocations without turning it into a reusable permit; mint authority only from a fresh human confirmation in the apply process.

### Implementation Steps

1. Add private immutable review files and compare-and-swap state in XDG state (`0700` dirs, guarded `0600` files, fsync file/directory; reuse checked `DerivedStore` primitives where their contracts fit). Scope by checkout with a single authoritative per-proposal head recording selected revision, digest, lifecycle state, intent reference and sequence. Serialize updates with the vault lock from Task 8. An `APPROVED` record is prior human intent, never a sufficient apply credential. Audit transitions: `DRAFT→VALIDATED→PENDING→APPROVED|REJECTED`; validation failure may record `FAILED`, drift `STALE`; `APPROVED→REJECTED` on explicit withdrawal or valid subset selection; `APPROVED→APPLYING→APPLIED|FAILED|ROLLED_BACK`, or `STALE` before mutation. Verify prior and new head and sync durability before treating a transition as successful. Pending journals decide recovery necessity; an interrupted `APPLYING` never becomes retryable due to an absent queue update. Terminal failed/stale/rejected/rolled-back states require a fresh revision and confirmation. Persist the transition's immutable reason/actor metadata with its sequence, or a verified reference to already durable audit data.
2. `TerminalReviewGateway` opens the controlling TTY, projects exact digest/target list/batch risk and uses an unpredictable in-memory challenge. Approve records prior intent and per-item destructive/omission acknowledgement via a separate typed response; no `--yes`, generic risk wildcard, stdin piping, environment consent, stored challenge or browser flow. Apply opens a fresh confirmation for the **same** manifest and digest; require operator acknowledgement to pause Obsidian, Git and sync during mutation. Abort closed on cancellation, no TTY or stale intent. Future v2 clients need an equivalently trusted interactive adapter.
3. Extend the foundation request/decision types with a reviewed binding to exact scope, reviewed schema/digest, projection and acknowledgement digests; preserve the v1 defaults used by fakes. Add `ChangeApplier.apply_reviewed` and `recover` to the sole writer Protocol; do not introduce another writable port. Use `TrustedSession` and sealed `_issue` only in the trusted apply authority, with an in-memory single-use claim. Under the writer lease, compare the current head's sequence/revision/digest and exact intent against those shown before the prompt, repeat live binding checks, and durably consume intent/record `APPLYING` before preparation. One successful claim is threaded into preparation; preparation never claims again. A newer revision, withdrawal, stale intent or uncertain persistence prevents preparation. Bind scope from `ReviewedChangeSet`; production legacy `apply` refuses unsupported v1 apply while fake workflows remain covered.
4. Use existing diagnostics/error projections for stderr and JSON. Persist exact authorized reasons and typed OS error context (`op_id`, step, errno, relative path) only in private audit state, separately from telemetry. No credentials, prompts, source excerpts, raw OS exception strings or absolute paths. Audit access explicit, bounded and local. If audit/claim persistence is uncertain, block writes; reconcile journal/receipt/intent on next command.

### Required Interfaces and Contracts

- `record_intent`, `begin_reviewed_apply`, `claim`, `load_verified_receipt` operate on exact immutable revision and checkout. Locks are acquired in a fixed order: root coordination lock, then any state or index lock; prompts run outside the root lock; compare binding again after reacquiring.
- `already_applied` returns only the verified immutable receipt for the same checkout, exact version/digest, and matching postimages/final revision; it is read-only and no permit is minted. Missing/stale receipt denies retry. Recovery may compensate only the durable authorized transaction and cannot apply a newly supplied plan.

### Requirement Evidence

Original Request required scope 2–3/7–8/10, ADR 0003 Decision, `ports.py` separation, reconciliation R3/R4/R8–R10.

### Error Handling and Logging

Return `APPROVAL_REQUIRED`, `APPROVAL_INVALID`, `REVIEW_REQUIRED`, `BUSY`, `STALE_REVISION` or `RECOVERY_REQUIRED`. DEBUG request/transition IDs; INFO state/receipt; WARN code, no audit text or sensitive fields.

### Tests

TDD against mismatched or replayed authority, wrong checkout/revision/scope/schema, different postimage with same ID, missing TTY, scripted stdin, declined confirmation, two apply attempts, uncertain intent writes and terminal control content. Pause one process at approve/apply confirmation while a second publishes a valid subset or withdraws approval; the first must not claim or prepare. Inject interruption between child staging and head publication; reopening observes either the intact parent or its complete transition, never two actionable revisions. Extend foundation fake tests. Use injected terminal input at the trusted test seam only.

### Acceptance Criteria

Persistent state cannot authorize by itself. Only the exact reviewed fresh confirmation can produce a single successful claim; no rejected, stale, foreign or replayed token touches canonical data.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_review_authority.py tests/unit/test_approval.py tests/integration/test_contract_flow.py`; `.venv/bin/python -m mypy`; expect the v1 foundation and v2 contract checks to pass.

## Phase Risks and Mitigations

- Bounded one live scan and one overlay per validation; reuse the read view, and compare deterministically. No LLM, embedding, network, Git mutation, external renderer or dependency addition. AST/capability expansion is deferred to Task 11 before production activation.
- License check: `git diff --exit-code "$phase_base" -- pyproject.toml requirements/` against this phase's starting commit; only existing stdlib and first-party interfaces. No new tools.

## Phase Completion Checklist

- Tasks 4–6 pass their Linux checks; v1 compatibility tests remain green; update only Tasks 4–6 in the index.
