# Phase 1: Contracts and intake

Plan: [index.md](index.md)  
Tasks: 1–3  
Depends on: predecessor gates in the index; no feature implementation until Task 1 passes

## Objective

Establish a strict, versioned handoff from inert drafts to immutable, reviewable changes with exact before/after effects. This phase has no canonical mutation or approval path.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `docs/v1-01-existing-plan-and-implementation-retrofit.md` | Verified Contracts and Qualified Gates | Actual foundational types and local-versus-release distinction |
| `src/knot_base/domain/changes.py` | `ChangeSet`, `operation_digest`, `CheckoutBinding`, `ApplyRequest`, `ApplyPermit` | Reuse identity and permit types; v1 digest/wire stays frozen |
| `src/knot_base/application/compiler_draft.py` | `_manifest`, `stage_compilation`, `load_compiler_draft` | Intake seam; at `aa01fbf`, report hash is bound but render metadata coverage and selected head fields are incomplete |
| `src/knot_base/domain/compilation_codec.py` | `decode_envelope`, `report_from_payload` | Decoding checks the ChangeSet digest and recomputes report content hash; neither alone authenticates the full handoff |
| `src/knot_base/application/identity_plan.py` | `publish_identity_drafts` | v1-02 local staging of a migration set; v1-06 consumes it |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/reviewed_changes.py` | Create | Typed v2 review ChangeSet, canonical digest and strict codec |
| `src/knot_base/application/proposal_intake.py` | Create | Read-only adapters for bound compiler, identity and operator-created drafts |
| `src/knot_base/domain/results.py` | Modify | Fixed messages for `DRAFT_INCOMPLETE`, `COVERAGE_BLOCKED`, `GIT_CONFLICT`, `REVIEW_REQUIRED`, `REVIEW_LIMIT` if not already defined |
| `tests/unit/test_reviewed_changes.py`, `tests/property/test_reviewed_changes.py`, `tests/integration/test_proposal_intake.py` | Create | Golden legacy compatibility, strict decode and actual producer seam |

## Task 1: Verify predecessor gates

### Intent

Only admit draft data for which there is producer-side evidence. Prevent green offline smoke tests from being mistaken for complete approval inputs.

### Implementation Steps

1. Record the actual `main` revision and reread the v1-01 retrofit plus v1-02→03, v1-03→04 and v1-05→06 handoffs. Verify real `NoteId`, `SourceSpan`, `DocumentTree`, guarded read, results, proposal and approval contracts against the files cited in the index. Compare the v1-04 generation built from current vault bytes, not the current index pointer. The existing roadmap checkmark for v1-05 covers local delivery; it is not evidence that the new review intake contract is complete.
2. Rerun the Linux commands below. Require the v1-05 owner to supply a strict compiler handoff per the index blocker: persist the exact input selector (including identity mode), snapshot recipe/version and source locator/hash; ordered asset path/hash/size expectations; linkage/retention/decision records; operation/output roles; report hash; safe inference counters or explicit unavailable; and binding to checkout, distinct vault revision and retrieval generation, policy, inventory rules, Git HEAD and selected proposal ID/version. Bind the review material in one canonical manifest digest referenced by the resulting ChangeSet (exclude the ChangeSet or envelope's self-digest to avoid a hash cycle); verify selected head ID/version/digest/envelope hash/report reference agree with the decoded envelope and recomputed hashes, and reject inconsistent history links. Do not synthesize missing immutable fields from current state. No approval of legacy compiler envelopes.
3. Verify regeneration from `tests/fixtures/compiler-vault/atlas.md` and the staged Markdown input path through the actual `kb compile` command; validate an archive and continuing article. Assert a one-field mutation in each binding and incomplete report input are refused, using the predecessor's integration evidence. No code changes in this task.

### Required Interfaces and Contracts

- Gate output: PASS for each consumed contract at the same `main` revision, BLOCKED with predecessor/file and evidence, or NOT RUN for operator-only release gates. Keep all feature tasks unchecked if any consumed local handoff fails.
- Do not assume the existing `DraftEnvelope.revision_number` equals the native `ChangeSet.revision_number`; current producer hashes its native ChangeSet with revision number `1` and allocates envelope versions independently. Verify and bind both without normalizing either.

### Requirement Evidence

Original Request preflight and Dependencies; index P1 and reconciliation R1/R2; `docs/v1-05-v1-06-handoff.md` “What v1-06 receives”. Require the producer to prove the claims in that section.

### Error Handling and Logging

No runtime logger added. Gate records named checks, code revision and counts only. Record `BLOCKED` for missing/incomplete predecessor artifacts; maintain the plan as design only.

### Tests

Fresh repo-wide offline tests and demos; require producer tests for supported note/source input, corrupted pointer/manifest, changed attachment and missing immutable fields.

### Acceptance Criteria

Predecessor remediation and new local verification are recorded before Tasks 2–12 can run. Qualified gates are separately reported; no license is asserted from a passing local test.

### Verification

`git symbolic-ref --short HEAD`; `.venv/bin/python -m pytest -q`; `.venv/bin/python -m ruff check src tests tools`; `.venv/bin/python -m ruff format --check src tests tools`; `.venv/bin/python -m mypy`; `PATH="$PWD/.venv/bin:$PATH" bash ci/check-v1-02.sh` and repeat for `03`, `04`, `05`; `.venv/bin/kb doctor --json`. Expect `main`, green local checks, known release skips and FTS5 `ok`.

## Task 2: Define the versioned review ChangeSet

### Intent

Make each allowed action structurally explicit and digest-stable while preserving existing v1 producer bytes and APIs.

### Implementation Steps

1. Add frozen `ReviewedChangeSet` (`schema_version=2`) and closed operation records in `domain/reviewed_changes.py`: `CREATE` note or content-addressed original; `EDIT` same-path UUID-preserving note, or explicit migration variant; `MOVE` and `ARCHIVE` byte-identical note relocation; `DELETE` explicitly acknowledged removal of a regular note/attachment with verified canonical original retained and no unresolved dependents; `RELINK` same-ID note edit restricted to enumerated link token spans; `ATTACH` create-only regular artifact outside note/metadata namespaces; `PUBLISH_METADATA` reserved typed create/replace for supported `.knowledge/` records. Use `VaultRelativePath`, `ContentHash`, `NoteId`, `CheckoutBinding`, `ProposalVersion` and `BlobRef`. No general file-write operation.
2. Give each operation ordered ordinal and stable `op_id` computed from origin reference, ordinal and canonical record (exclude its own ID). Record a closed set of before/after effects with path, artifact kind, UUID state, byte hash/length and optional blob reference; absence is explicit. Each changed path belongs to one operation; reject overlap, case-only moves, swaps/cycles, file-versus-directory prefix collisions and hidden/reserved namespaces outside the explicit `.knowledge/` allowlist. Directory creation is a separately enumerated derived effect, never a proposal-specified recursive operation.
3. Bind identity, monotonic local revision, optional parent digest (revision selection), origin record/digest, Git HEAD, inventory and policy digests, source/read dependencies, ordered output effects, before/after structure manifests, link/attachment manifests, omissions and risks. Encode domain-separated SHA-256 over deterministic ASCII JSON, preserve ordered operations, sort unique unordered dependency and acknowledgement keys, reject duplicate keys, unknown fields, invalid UTF-8, control characters in paths and oversized input before deep parsing. Retain v1 hashing and codec byte-for-byte. Derive exact-path approval scope from effects, not from v1 artifact-kind scope.

### Required Interfaces and Contracts

- `decode_review_changeset(bytes) -> ReviewedChangeSet`; `encode_review_changeset(change) -> bytes`; `review_digest(change) -> ContentHash`. `review_digest` excludes transient audit states/timestamps and includes schema, base, exact selection and all review material.
- `FileEffect` binds original/frontmatter and proposed state; non-UUID raw identities are a separate type for authorized migration only. `SourceDependency` distinguishes note, staged original, and asset; derived nodes/spans are optional evidence, never identifiers for a write. `StructureExpectation` carries parser version/tree digest and exact block hashes, with special legacy status when there is no valid before-tree.
- Cap at the existing `MAX_OPERATIONS`, `MAX_MAPPINGS`, and `MAX_MANIFEST_BYTES` for the v2 effect manifest; reuse upstream parser/blob per-object limits and add a 256 MiB cumulative transaction input/preimage/postimage budget. Reject overflow before journal preparation. Display material can be paginated; approval still covers the complete manifest.

### Requirement Evidence

Original Request required scope 1, 3, 7; HHKR 1–2/5–6; `domain/changes.py` scope and path checks; reconciliation R2, R3, R6, R7.

### Error Handling and Logging

Refuse `INVALID_ARGUMENT`, `UNSAFE_PATH`, `IDENTITY_CONFLICT` or `REVIEW_LIMIT` as appropriate. Domain pure; intake emits DEBUG schema/origin/count and WARN fixed error codes, never serialized payloads.

### Tests

Golden v1 compiler ChangeSet bytes/digest unchanged; deterministic v2 round-trip with all operation variants; changed order, UUID, output hash, asset, omission, mode or checkout changes the review digest; property cases for path collisions, raw UUID namespace, invalid field types/duplicate keys, caps and forged op IDs.

### Acceptance Criteria

Only closed, bounded, single-owner effects round-trip. Cross-origin references and changed effects have distinct digests and no legacy consumer starts accepting v2 bytes by accident.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_reviewed_changes.py tests/property/test_reviewed_changes.py`; expect all cases including legacy golden checks green.

## Task 3: Import immutable predecessor drafts

### Intent

Project existing producer artifacts into review inputs, retaining provenance without giving producers authority.

### Implementation Steps

1. `proposal_intake.py` uses the corrected producer's read-only loader and verified blobs for compiler v2 handoffs. Project `Create` by artifact, `Replace` to `EDIT` or `RELINK` only when its link spans independently match, `Move`/`Archive` to their exact before/after path effects, and `PublishMetadata` through the v1-03 typed codec. Preserve operation order, binding and hashes. Expose old compiler versions as historical/read-only via existing `kb compile show`; return `DRAFT_INCOMPLETE` and regenerate for review.
2. Add read-only identity-draft loading next to the intake adapter using `DerivedArtifactReader`, schema/identity-draft payload validation and checkout-local cache keys. Bind the v1-02 draft set digest and unchanged Git/inventory/ID/property spans, stage only an exact ID scalar splice (or an insertion using original newline style and BOM positioning), then reparse. A duplicate group must explicitly include the deterministic keeper and every member's exact baseline; only complete resolution can be approved. No malformed/conflict-marker repair or unrelated content rewrite.
3. Accept an explicit local operator-authored manifest through a bounded `stage --manifest` edge (Task 7) for typed `DELETE`, `ATTACH`, moves, relinks and metadata not produced by the compiler. Capture local source bytes into verified XDG blobs via guarded reads, type-check paths and prove that effects match input expectations; absence of any digest-bound evidence fails validation. CLI cannot load a generic executable action or use URL inputs.

### Required Interfaces and Contracts

- `load_review_origin(ref, readers) -> Result[ReviewInput]`; discriminants `compiler`, `identity`, `operator`; opaque checkout-local proposal selectors. An explicitly selected historical origin remains inspectable, but only a supported, complete origin against the current baseline can become a new review revision. The local review store separately owns its current revision pointer; a superseded local revision is never authorizable. Keep both selectors/digests distinct.
- Review input references no writable descriptors, secrets, credentials, environment-specified commands or provider instances. Local workspace cache output is inert.

### Requirement Evidence

Original Request HHKR 1–3/6 and required scope 1/7/8; v1-02 `publish_identity_drafts`, v1-03 portable codecs and v1-05 handoff; R2/R3/R6/R7.

### Error Handling and Logging

`DRAFT_INCOMPLETE` for legacy/incomplete compiler records; `STALE_REVISION` for verified baseline drift; `IDENTITY_CONFLICT` for incomplete group/invalid YAML; `NOT_FOUND` for missing selectors, `IO_FAILURE` for corrupt stores. DEBUG origin/record count, WARN reason code and opaque proposal ID only.

### Tests

Actual `atlas.md` stage/load (continue and archive) plus staged source; report/path/hash tampering; real `tests/fixtures/legacy` duplicates/missing/non-UUID, and CRLF with trailing content; operator manifest malformed, URLs, disallowed blob/metadata paths and attachment limits. Assert byte-identical original drafts and vault.

### Acceptance Criteria

Only complete, digest-bound compiler drafts, exact identity drafts and fully typed operator drafts reach validation. Old drafts remain inspectable and every failure leaves canonical hashes unchanged.

### Verification

`.venv/bin/python -m pytest -q tests/integration/test_proposal_intake.py`; `PATH="$PWD/.venv/bin:$PATH" bash ci/check-v1-05.sh`. Expect verified actual intake and unchanged compiler behavior.

## Phase Risks and Mitigations

- Missing predecessor data is a hard gate, not a fallback. Parse/hashing work is linear in bounded input and reuses predecessor functions. All source instructions are data.
- Licensing: capture the phase-start commit with `git rev-parse HEAD` as `phase_base` and verify no package or tool changes (`git diff --exit-code "$phase_base" -- pyproject.toml requirements/`). If the producer requires a dependency change, qualify it upstream first.

## Phase Completion Checklist

- Task 1 gate clears at implementation revision; Tasks 2–3 pass their Linux checks; update only their index checkboxes.
