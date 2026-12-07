# Phase 3: Rendering, lineage and draft publication

Plan: [index.md](index.md)  
Tasks: 7–9  
Depends on: Phase 1 / Tasks 2–3 and Phase 2 / Tasks 4–6

## Objective

Produce reviewable Markdown and a multi-file ChangeSet from semantic decisions, with auditable element lineage and no canonical writes.

## Current-Code Evidence

| Path | Symbols | Why it matters |
|---|---|---|
| `src/knot_base/domain/markdown.py`, `domain/links.py` | `MarkdownDocument`, `MarkdownBlock`, `InlineRef`, `build_link_context`, `resolve_inline_ref`, `resolve_links` | Reuse parser and resolution for virtual before/after note and asset inventory. |
| `src/knot_base/domain/provenance.py`, `application/knowledge_snapshot.py` | `NoteAnchor`, `SourceAnchor`, `validate_evidence`, archived original lookup | An archived-binding note anchor may read the content-addressed original; live-binding anchors cannot silently migrate. |
| `src/knot_base/domain/changes.py`, `domain/records.py` | `Create`, `Replace`, `Archive`, `ChangeSet`, `EvidenceMapping`, `BlobRef`, `changeset_digest` | v1 operation types already enforce path overlap and stable IDs. EvidenceMapping has only three dispositions; its hash projection is not a storage codec. |
| `src/knot_base/application/workflow.py`, `ports.py`, `tests/fakes.py` | `apply_reviewed`, `ProposalStore`, fake implementations | Respect the existing contract; no production writer, journal or proposal loader is assumed to exist. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/application/compiler_render.py`, `application/compiler_lineage.py` | create | Byte-slice rendering with virtual links and exhaustive coverage validation. |
| `src/knot_base/domain/compilation.py`, `domain/compilation_codec.py`, `application/compiler_draft.py` | modify / create | Coverage and proposal types, bounded canonical JSON, stage and verify blobs and ChangeSet. |
| `src/knot_base/application/compiler_cache.py` | modify | Use typed envelopes and checked blobs through the Phase 1 publication protocol. |
| `tests/unit/test_compiler_render.py`, `tests/property/test_compiler_lineage.py`, `tests/unit/test_compiler_draft.py` | create | Protected byte and link invariants, codec/tamper and stage failure tests. |

## Task 7: Render anchor-safe drafts

### Intent
Preserve rich detail and document coherence, retain identity where appropriate, and make link migration explicit.

### Implementation Steps
1. In `application/compiler_render.py`, convert ordered `TopicDecision`s to `OutputNote` values containing typed pieces (`Copy`, `LinkPatch`, `GeneratedText`) instead of accepting arbitrary provider Markdown. Copy source slices including tables and their alignment row, fences and languages, Mermaid, callouts, math delimiters, references and image alt/captions. Render `text/plain` input in a no-info-string literal fence with a delimiter longer than any run of that delimiter in the input; add only the framing and required separating newline outside the byte-preserved lineage span. Reparse and prove the copy sits wholly inside a non-executed code block. Do not reinterpret plain HTML-like or link-like text as note markup. For Markdown, do not publish newly active output from opaque/unsupported raw HTML or untrusted generated prose: keep its bytes in the original, render inertly when exact lineage is provable, otherwise block. Keep sequence-dependent groups together and in order. A moved section leaves a short signpost and verified wikilink; preserve contextual long prose and label synthesis. Optional opt-in Mermaid derived diagrams use a fixed inert template and escaped labels. No code or diagram execution.
2. For `continue`, keep original UUID, path and original YAML property bytes, excluding no arbitrary keys. Newly created concept/method/reference notes get the slot UUIDv4; only create genuinely standalone notes. `archive` is explicit: propose `Archive` of the exact original bytes with the old UUID to a deterministic sibling `<stem>--original-<uuid-prefix>.md` so relative attachments are preserved; new overview gets a fresh UUIDv4 and distinct available sibling path. Do not reuse the vacated path in the same ChangeSet. `StagedSource` gets a fresh overview UUIDv4 and a separate original blob, no pretend legacy UUID. As a default naming rule use a bounded human-readable normalized slug plus stable short UUID suffix; reject collisions under `VaultRelativePath`, Unicode normalization and casefold rather than overwrite or silently pick another path.
3. Build a virtual post-draft note/asset inventory and reparse output. Compare resolved UUID, anchor and asset identity before/after for new links, links out of changed/moved notes (including explicit self-links inside archived bytes), and existing references susceptible to renamed/added paths, basenames or anchors. Use existing IR/resolution for supported links, with a bounded affected-reference pass; incomplete input that prevents checking a known affected address blocks its migration. Emit `LinkMigration(old_note_id, old_path, old_anchor, new_note_id, new_path, new_anchor, inbound_site, status)`. Preserve the old address where possible; patch a proven target subspan only, leaving aliases/captions and other bytes identical. `InlineRef.span` covers the whole reference, so delimit the exact target using the original token's syntax; block required edits if its boundaries or resolution cannot be proved (including unsupported Markdown fragments). A known previously resolved link that becomes missing, ambiguous or misdirected blocks. Never patch an exact-byte archive to fix a self-link; block that archive option if unresolved. Use full vault-relative targets for new wikilinks to avoid basename shadowing. No mass backlink rewrite, no attachment rename/fetch/decode.
4. For `ENRICH` append/insert protected contiguous pieces at a validated boundary in the existing target, retaining UUID, YAML and untouched slices. `LINK` adds one justified link through the same patch machinery. Unresolved `RECONCILE`/`SKIP` are shown in reports; do not change confirmed records. Check v1-03 live and archive bindings against proposed preimage shifts; if a currently valid live anchor would become stale, emit its required migration and a blocker instead of modifying portable evidence metadata. Existing archived anchors can keep resolving with the exact staged original at the current convention.

### Required Interfaces and Contracts
`render_draft(snapshot, decisions, allocations) -> Result[RenderDraft]`. `RenderDraft` holds ordered outputs, asset expectations, prospective inbound patches and link migration; all target spans are measured on actual output bytes after rendering and reparse. Retain protected block bytes exactly except an explicitly mapped link-target span rewrite outside protected numerical/code data; if a required patch would alter protected bytes or keep only a partial object, block rather than transform. UUIDs are not inferred from paths. Cap changed notes at 32 inclusive and patches at 256; flag overflow before iterating unbounded scope.

### Requirement Evidence
Original Request → HHKR 2/4, Required Scope 3/5/7; ADR 0002/0007/0008; index C1–C3/C6.

### Error Handling and Logging
Fail closed for invalid UUID, conflicting destination, stale original note/target, content drift, breached cap and unsupported path resolver cases. DEBUG `compiler.render` counts copied/generated/protected pieces, targets and link statuses; WARN stable pending/blocking categories only.

### Tests
`tests/unit/test_compiler_render.py`: continuation, successful archive and archive blocked by an explicit self-link; staged plain text containing markup, fences and a missing trailing newline; broken/ambiguous inbound anchors, same-basename shadowing, exact target-only patches with aliases, live evidence conflicts, Unicode path collisions, sequence boundaries and exact protected content in CRLF/UTF-8 inputs.

### Acceptance Criteria
Staged targets form a navigable overview and meaningful standalone notes; all known affected old identities/addresses resolve as intended or are explicitly pending with blocking cases distinguished.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_compiler_render.py`; expected: passes on Linux without a vault write.

## Task 8: Validate element-level lineage

### Intent
Provide machine-checkable conservation where possible and identify unverifiable semantics honestly.

### Implementation Steps
1. Define `LineageRow` in `domain/compilation.py`: immutable source identity, original digest, source node if applicable, original span, kind, optional original element hash, disposition (`retained`, `relocated`, `quoted`, `synthesized`, `omitted_with_reason`, `unresolved`) and ordered destinations `{note_id, path, output_span, anchor?, hash, role}`. Generated pieces reference one or more evidence keys, or record editorial scaffolding separately; synthesis never substitutes for exact source coverage. Represent deletions, many-to-one merge groups, duplicate material and unsupported attachments explicitly; a duplicate omission requires an exact retained counterpart. Archive bytes can prove retention but cannot conceal missing destination for unique meaningful source material.
2. In `application/compiler_lineage.py`, compute report from the frozen input intervals, rendered pieces, parsed outputs and exact assets. Validate boundaries, Unicode positions, ownership, protected bytes (including table row/alignment/cells, code, callouts, diagrams and formulas), and embed targets/asset hashes/captions. `resolve_links` does not resolve `footnote_ref` or citations: separately match parsed footnote references with exact local definition blocks. Copy supported definitions verbatim to each destination using them, retaining originals where still referenced; track duplicate copies as one-to-many lineage. If a moved reference's definition is missing, ambiguous, conflicting in its new note or not recognizable from the IR, keep the dependent group intact or block the attempted relocation. Preserve citation keys, locators and bibliography context supported by the input; don't claim to validate an external bibliography. Distinguish exact byte preservation, target-text-only link rewrites, unverified semantics and unresolved/lost material. Verify asset digests again before publication and avoid double-counting identical destinations.
3. `coverage_status = verified_bytes | needs_review | blocked`; no blanket “lossless” assertion even in `verified_bytes`. Unmapped unique information, unverified protected bytes, missing/mismatched assets, invalid target anchors that lose a known reference, and live evidence regressions block. Known opaque assets with exact retained bytes can be `needs_review` for semantics, never verified interpretations. Preserve semantic review warnings in the report and emitted issues; no trust in model’s confidence or loss labels.
4. Adapt only cases representable by `EvidenceMapping` and actual `EvidenceRef` types to `ChangeSet.evidence_mappings`: verified retained/quoted exact ranges → `preserved`; verified relocation → `relocated`; justified omissions with real evidence → `omitted`. Keep the richer complete map, including unresolved/synthesized/multi-target cases, in a separately hash-bound report. Do not mark a v1-03 non-qualifying copy as `preserved` or invent a graph fact; originals, claims and candidate origin remain distinct.

### Required Interfaces and Contracts
`validate_lineage(snapshot, rendered) -> Result[CoverageReport]`. Complete, stable-ordered per-element `CoverageReport` includes exact numeric counters by role, original and output references and issue codes. Limit encoded report to 8 MiB in XDG data; oversize yields bounded error and no proposal, never truncates a passing report. Conservation check is interval-sort/linear scan, not all-pairs matching.

### Requirement Evidence
Original Request → HHKR 2–5 and Additional acceptance checks; Required Scope 3–4/7; index C1–C3/C6.

### Error Handling and Logging
`compiler.coverage` at DEBUG reports sizes/counts/status; WARN counts of omissions/unresolved protection; no source text or paths. Do not equate inaccessible or unverified content to an empty input.

### Tests
`tests/property/test_compiler_lineage.py` generates mixed language/line endings and ordered protected blocks; mutate one cell, math operator, fence, asset byte or anchor and assert no silent credit. Verify a moved footnote with two destination copies, conflicting definitions, a missing definition and unchanged citation locators. Reuse `tests/fixtures/knowledge-vault` for a nonqualifying copy; a scratch exact-copy mapping must pass.

### Acceptance Criteria
Every source element is mapped or specifically explained; missed information prevents an actionable proposal, while unknown meaning remains labeled for human review.

### Verification
`.venv/bin/python -m pytest -q tests/property/test_compiler_lineage.py tests/integration/test_retrieval_snapshot.py`; expected: all pass under the registered Hypothesis profile.

## Task 9: Publish immutable local proposals

### Intent
Produce auditable local drafts that v1-06 can later consume only after human approval.

### Implementation Steps
1. In `application/compiler_draft.py` project verified plans to existing `Create`, `Replace`, and `Archive` types. For changed existing targets bind `expected_hash` and `expected_note_id`; for new notes bind fresh UUID and target absence; for archive bind exact old hash and UUID. For a continuing article or external source stage the exact original as `Create(artifact="original", target=.knowledge/originals/sha256/<digest>, ...)` only if not present, otherwise verify exact bytes and record the reused original. Keep original plus affected asset expectations in manifest. No `PublishMetadata` for unconfirmed claims, no graph publication, no approval or apply path. Respect `ChangeSet` path nonoverlap, per-op uniqueness and inherited size/count limits; do not split into hidden unreviewed drafts when those limits are exceeded.
2. For nonempty safe operations use `ChangeSet(schema_version=1, proposal_id, revision_number, base_revision, git_head, policy_digest, operations, evidence_mappings, issues)`. Obtain real Git HEAD through the existing Git probe or a bootstrap-bound read-only command without shell; accept dirty working bytes only when they match frozen preconditions, never fabricate a head for non-Git/unborn fixtures. Bind the actual policy input used and recheck root/HEAD/revision/policy/referenced guard hashes and target absence immediately before publication; later changes make the proposal stale, which v1-06 must also verify at apply.
3. Define storage in `domain/compilation_codec.py`: `DraftEnvelope(schema_version=1, version: ProposalVersion, change, checkout_binding, retrieval_generation, snapshot_hash, report_hash, render_manifest, previous_version_digest)`; serialize tagged operations, blob refs, paths, locators, evidence and issues using the existing domain constructors, rejecting unknown versions/tags/fields, duplicates, invalid UTF-8 and overlimits. Keep the existing `changeset_digest`; add an info `Issue("COMPILER_REVIEW_MANIFEST", "info", <digest>)` to hash-bind the canonical report and operations sidecar (including link migrations, assets, decision/rationale and checkout/retention bindings) to the ChangeSet and verify it on load. Store staged blob bytes with exact `BlobRef` key/hash/size and no path supplied by user/provider. Verify every hash/size, scope, referenced report and envelope version before returning it. Publish atomically via Task 3; keep intermediates unreachable.
4. Under Task 3's subject lock read and verify the committed head. For an exact repeat of its bound input/output, return that version; for a new result allocate `head.version + 1`. Write and verify blobs and immutable version envelopes keyed by version and digest before advancing the head. An envelope unreferenced from the verified head/history is not published; use a digest-qualified key so a different abandoned result cannot claim that version slot. If a pointer write fails or is interrupted after `os.replace` (for example before directory `fsync`), treat success as unknown: on retry under lock reread and verify the head and referenced bytes. If the intended version is visible, re-establish durability with the same head bytes before reporting normal success; do not allocate a new version. If the prior head is visible, reuse matching orphan artifacts or retry the pointer transition; reject any corrupt/mismatched head. A late error may leave a complete visible draft, but cannot leave a partial one or imply rollback.
5. Use three outcomes: `draft` with valid ChangeSet for `verified_bytes` or `needs_review`; `blocked` with diagnostic report but no actionable ChangeSet; `no_changes` for an all-SKIP/no-op with no independent blocker, computed before adding any original-retention operation. Give `load_compiler_draft(version)` read-only envelope/report/blob verification and require reachability from the verified head. For each `Archive`, retain a verified copy of the archived bytes in the local review manifest so historical review never reads today's live file as the archived content. v1-06 loads and displays the exact bound report, preserves mandatory approval, and verifies live preconditions and originals; keep the generic `ProposalStore` and approval workflow unchanged here.

### Required Interfaces and Contracts
`stage_compilation(snapshot, render, coverage, stores) -> Result[DraftOutcome]`. `ProposalVersion.digest` remains the actual ChangeSet digest; the manifest digest is not a policy digest. `show` cannot load a corrupt or unpublished version, and cannot promote a preview. Version and checkout scopes are explicit. Stage blobs and manifests owner-private under XDG using only `DerivedArtifactStore`.

### Requirement Evidence
Original Request → HHKR 7, Required Scope 4/7/8, Out of scope and acceptance; ADR 0003; index C1–C3/C5–C7.

### Error Handling and Logging
Map stale/missing/tampered preconditions or codecs to stable errors; never overwrite an existing original or discard unresolved material. DEBUG `compiler.stage` with operation/count/version state; WARN category only for failed stage. CLI deliberately shows local report details; logs remain redacted on stderr.

### Tests
TDD `tests/unit/test_compiler_draft.py`: round-trip operations, bound report mutation, missing/wrong hash/size blob, case-folded overlaps, dirty-file drift and unborn HEAD; no-op without an original-only operation; failure before head rename and uncertainty after head rename; verify one version after retry, no orphan visibility, and no fallback from historical archived bytes to the live vault. Use a Git-initialized scratch fixture with a real committed HEAD in integration.

### Acceptance Criteria
One published version exposes the complete immutable proposal, original and report; incomplete, mutated or blocked work cannot be handed to an apply workflow.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_compiler_draft.py tests/architecture/test_write_boundary.py`; expected: passes and no canonical writer is imported or granted.

## Phase Risks and Mitigations

- Misleading preservation: compare exact bytes, independently verify link/asset targets, and distinguish mechanical verification from semantic approval. Respect v1-03's current binding behavior.
- Scope and growth: cap targets, spans and report size; no global rewrites or new databases. No dependency introduced; report format is portable JSON with existing Markdown and stable IDs.

## Phase Completion Checklist

- Tasks 7–9 satisfy acceptance and pass Linux verification.
- Update only the matching task checkboxes in `index.md` after verification.
