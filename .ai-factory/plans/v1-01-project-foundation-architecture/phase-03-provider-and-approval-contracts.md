# Phase 3: Provider and approval contracts

Plan: [index.md](index.md)\
Tasks: 7–9\
Depends on: Phase 2 / Tasks 4–6

## Objective

Expose typed, provider-independent contracts and prove the canonical write boundary with in-memory adapters and a defensive architecture test. Define the seams for later writes, recovery, ingestion and indexing.

## Current-Code Evidence

| Path | Symbols and status | Integration |
|---|---|---|
| `src/knot_base/domain/results.py` | Planned `Result[T]`, `Issue`, `Error` (Task 4) | All application-facing ports use these types. |
| `src/knot_base/domain/identity.py`, `src/knot_base/runtime/paths.py`, `src/knot_base/runtime/safe_read.py` | Planned `VaultFingerprint`, `VaultRelativePath`, guarded path reads (Task 5) | Extend the pure types in the domain; keep Linux logic outside domain. |
| Repository root | No installed adapters, migrations, parser or index exist | Only contracts, validation, wiring and fakes are added. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/identity.py`, `src/knot_base/domain/records.py`, `src/knot_base/domain/changes.py`, `src/knot_base/ports.py` | Extend `identity.py`; create the others | Value types, hashes, result payloads and Protocols. |
| `src/knot_base/application/workflow.py`, `src/knot_base/bootstrap.py` | Create | Capability-scoped composition and fail-closed apply seam. |
| `tests/unit/test_identity.py`, `tests/architecture/test_port_typing.py`, `tests/fakes.py` | Create in Task 7 | Identity validation, representative structural type checks and initial test fakes. |
| `tests/unit/test_changes.py`, `tests/unit/test_approval.py`, `tests/architecture/test_write_boundary.py`, `tests/integration/test_contract_flow.py` | Create in Tasks 8–9 | Property tests, approval seam and test-only flow. Tasks 8–9 extend `tests/fakes.py`. |

## Task 7: Define typed records and provider ports

### Intent

Let later plans implement and swap adapters with stable data shapes and explicit dependencies.

### Implementation Steps

1. In `domain/identity.py`, define checked immutable `NoteId` (UUID version and RFC variant validated; canonical YAML is lowercase hyphenated), `VaultRelativePath`, `ContentHash` (64 lowercase hex), and disjoint `NewType` or frozen wrappers for `SourceId`, `ChunkId`, `ProposalId`, `BlobKey`, `Revision`, `JobId`, `CacheKey`, `VaultFingerprint`. `Revision` is a digest of a declared read scope, not Git HEAD. Do not use note IDs as storage keys for sources/chunks. Chunk IDs are tied to source content, parser version and stable locator; detailed derivation belongs to 03. New notes get new UUIDv4 from the injected ID factory. Missing, invalid, or duplicated legacy IDs are findings; skip ambiguous identity resolution and produce an explicit reviewed migration later with prior-value/path mappings. No automatic rewrite, filename-derived UUID or collision overwrite.
2. In `domain/records.py`, define frozen minimal values rather than dicts: `SourceRef(id, content_hash, media_type, size)`, `BlobRef(key, content_hash, size)`, `EvidenceRef(source_id, source_hash, locator)`, `Block(kind, text, evidence)`, `ParsedDocument(source, blocks, attachments, issues, parser_version)`, `VaultSnapshot(revision, git_head, entries)`, `Entry(path, raw_hash, size, note_id | None)`, `NoteSnapshot(entry, raw_bytes)`, `CanonicalRef(note_id, path, raw_hash)`. Use tuples and explicit value types/tagged kinds; locators are `byte_span(start,end)` over immutable source bytes or `section(label)` with provider-defined stable meaning; intervals are nonempty half-open; no external URL dereference. Preserve binary bytes via references, not via lossy string conversion. Use nominal DTOs for query, result, index batch, prompt/reply, vectors, compile request/result, job and audit, with contents specified by the rows below; no untyped transport maps at the ports.
3. In `ports.py`, implement `typing.Protocol` declarations, with `Result` on all calls and no provider implementation. The table is the final phase contract. In Task 7 introduce the independent rows; introduce `KnowledgeCompiler`, `ProposalStore`, `ApprovalGateway` and `ChangeApplier`, along with their ChangeSet-dependent DTOs, in Task 8. This avoids unresolved type imports at the Task 7 checkpoint. All return payloads below are wrapped in `Result[...]`:

   | Port | Method and payload |
   |---|---|
   | `VaultRepository` | `snapshot() -> VaultSnapshot`; `read(path: VaultRelativePath, at: Revision) -> NoteSnapshot` (raw Markdown bytes; non-Markdown asset metadata in snapshot) |
   | `DocumentParser` | `parse(source: SourceRef, content: bytes) -> ParsedDocument`; verify supplied digest, accept only bounded bytes, inert blocks and attachment refs |
   | `SourceStore` | `read(ref: SourceRef, limit: int) -> bytes`; `stage_local(content: bytes, media_type: str) -> SourceRef`; staging is temporary unapproved XDG input, archival is an operation in a ChangeSet |
   | `KnowledgeRepository` | `get(note_id: NoteId, at: Revision) -> NoteSnapshot`; `resolve(link: LinkQuery, at: Revision) -> tuple[CanonicalRef, ...]` (`LinkQuery` carries origin ref, text, optional heading/block anchor; no filesystem glob); report ambiguity |
   | `GraphExtractionProvider` | `extract(document: ParsedDocument) -> tuple[EdgeCandidate, ...]` (typed relation/endpoints, evidence, no authority) |
   | `GraphRepository` | `neighbors(note_id: NoteId, at: Revision, limit: int) -> tuple[Edge, ...]`; `replace_derived(batch: GraphBatch) -> None` (versioned local revision, edges and evidence; only rebuildable data) |
   | `RetrievalProvider` | `search(query: RetrievalQuery) -> tuple[SearchHit, ...]` (bounded text, limit and revision; each hit has `CanonicalRef`, rank and evidence) |
   | `EmbeddingProvider` | `embed(request: EmbeddingRequest) -> tuple[Vector, ...]` (bounded texts and configured model ID; vectors ordered by input, finite numeric values and validated dimensions) |
   | `LLMProvider` | `complete(request: LLMRequest) -> LLMReply` (bounded versioned text request and inert text reply, no tools, paths, raw credentials or permission fields) |
   | `KnowledgeCompiler` | `compile(request: CompileRequest) -> CompileResult` (source refs, pinned revision, policy digest → issues and zero or more draft ChangeSets, no persistent canonical side effects) |
   | `ProposalStore` | `save_draft(change: ChangeSet) -> ProposalVersion`; `load(version: ProposalVersion) -> ChangeSet`; local append-only proposal revisions, never approval authority |
   | `ApprovalGateway` | Composite protocol of `ReviewGateway.review(request: ReviewRequest) -> ReviewDecision` and `PermitVerifier.verify(request: ApplyRequest) -> ApplyPermit`; each use case receives only its narrower capability |
   | `ChangeApplier` | `apply(change: ChangeSet, permit: ApplyPermit) -> ApplyReceipt`; sole canonical mutation port; test-only in this plan |
   | `CacheStore` | `get(key: CacheKey) -> BlobRef | None`; `put(key: CacheKey, content: bytes) -> BlobRef`; key namespaces include provider/version/input/options; hash check on reuse |
   | `JobRunner` | `submit(spec: JobSpec) -> JobId`; `status(job_id: JobId) -> JobStatus`; `JobSpec` identifies an allowlisted task kind, refs and idempotency key; status has enum state and reason, never a command line |
   | `AuditStore` | `append(event: AuditEvent) -> None`; `read(after: int, limit: int) -> tuple[AuditEvent, ...]`; local monotonic sequence and redacted event metadata |

4. `domain` imports stdlib only; `ports` imports `domain`; `application` imports `domain` and `ports`; concrete adapters implement ports and import inward only. Diagnostics and Linux runtime utilities hold platform concerns; `bootstrap.py` is the only composer binding concrete adapters, with separate explicit bundles for analysis, review and apply. `cli` invokes composed use cases. Future ACP/MCP/Obsidian use versioned DTO projections/application calls; no access to adapter internals, paths or approval authority via model outputs.

### Required Interfaces and Contracts

- Pass a bounded batch or explicit limit to data-heavy operations. Use deterministic lexical ordering for ties and propagate `STALE_REVISION` for mismatched snapshots; callers can then rebuild or request fresh evidence.
- Choose injectable deterministic fakes in tests and absent optional providers in production; no import-time provider discovery, global registry or plugin execution. `CacheStore` is the seam for a future optional private Git result provider that may publish only immutable content-addressed data under separate consent.

### Requirement Evidence

Original Request §3–§6 and vectorless/local-runtime principles. Index evidence and authorization rows; verify same note UUID across path changes and separate local fingerprint on another clone.

### Error Handling and Logging

Use Task 4 for invalid output/schema, unavailable adapter, stale result, ambiguous identity, policy denial and I/O failures. Record port kind, outcome and elapsed time only; no input strings or returned source content.

### Tests

In this task, create `tests/fakes.py` with structural `VaultRepository` and `DocumentParser` fakes and annotate assignments to their Protocol types. `tests/unit/test_identity.py` verifies UUID format/version, identity preservation across rename and invalid IDs. `tests/architecture/test_port_typing.py` runs strict mypy on a temporary source snippet passing `SourceId` to a `NoteId` argument and requires the expected incompatible-type diagnostic; the positive controls compile. Tasks 8–9 extend the fakes for the draft and approval flow.

### Acceptance Criteria

All independent Protocols defined in Task 7 import in a minimal environment; their fake implementations type-check without a vault writer, DB, embedding model or LLM. Task 8 completes the approval and ChangeSet-dependent port imports before Task 9 composes the use cases.

### Verification

`.venv/bin/python -m mypy --strict src/knot_base tests/fakes.py`; `.venv/bin/python -m pytest -q tests/unit/test_identity.py tests/architecture/test_port_typing.py`.

## Task 8: Define immutable changes and the approval seam

### Intent

Distinguish a draft from authorized data and specify safe apply/recovery obligations before a filesystem writer exists.

### Implementation Steps

1. TDD in `domain/changes.py`: `ChangeSet(schema_version=1, proposal_id, revision_number, base_revision, git_head, policy_digest, operations, evidence_mappings, issues)`. Operations are a tagged union `Create`, `Replace`, `Move`, `Archive`, `PublishMetadata`; `Create` has a target expected absent and staged `BlobRef`; `Replace` has target, expected raw bytes digest/optional note UUID and new blob; `Move`/`Archive` have source identity/digest and absent destination; `PublishMetadata` handles a reserved `.knowledge/` target with expected prior digest or absence and staged bytes. Use note, attachment, original, metadata as explicit artifact kinds; validate corresponding preconditions, and require stable note UUID for an ordinary replacement/move, except a separately tagged reviewed `id_migration` replacement with an explicit old/new identity record. A new note/migration captures a planned UUID before review. No unconditional overwrite or permanent delete. Reject duplicate destinations, conflicting path/operation assignments (including case-fold collisions at review), empty sets, unknown tags and oversized manifests; a swap or complex restructures must be decomposed into reviewable, conflict-free targets, preserving originals.
2. Add the four ChangeSet-dependent ports listed in Task 7 and their DTOs. `EvidenceMapping(evidence, output_path, output_locator, disposition, omission_reason)` requires a nonempty reason and no output location for an omission, or a complete output location and no omission reason for preserved/relocated evidence. Original materials stay immutable. `ReviewRequest(version, change_digest, permission_scope, checkout, rendered_preview)` shows the full operation/issue/evidence list. Derive preview only from hashed proposal data and verified staged bytes. `ReviewDecision` records approved/rejected in the trusted session. `checkout` is a `CheckoutBinding(fingerprint, device, inode)` taken from the trusted opened vault-root descriptor, never reconstructed solely from the path or an untrusted request. Use an injected binding in foundation tests. `ApplyRequest(version, change_digest, permission_scope, checkout, session_challenge)` contains no caller-supplied approval boolean. `ApplyPermit` is an opaque in-process capability issued and tracked by the trusted verifier, bound to all of these inputs; reject reconstructed, serialized, or foreign-session permits. Bind apply to the same live root instance; replacing a directory at the same path does not inherit approval. Audit metadata grants no authority.
3. Hash raw bytes with SHA-256 (no newline/encoding normalization). For change and operation digests project versioned primitive records: lowercase typed identifiers and digests, UTF-8 relative POSIX paths, integers/booleans/null, no floats, explicit tags; JSON `sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False`, encode ASCII, domain-prefix before SHA-256 (`knot-base:operation:v1\0`, `knot-base:changeset:v1\0`, `knot-base:revision:v1\0`). Preserve reviewed operation order and sort unordered mappings by an explicit stable tuple of refs and locators before encoding. Hash operation kind, paths, artifact kinds, preconditions, blob digest/size and mapping; hash proposal ID, revision, intended base and Git HEAD, policy, ordered operation digests and review-relevant evidence/issues. Exclude clocks and request correlation. Revision digest uses sorted declared root-relative entry identities/bytes digests plus declared scope; store Git HEAD separately to detect Git movement even if bytes match.
4. `application/workflow.py::apply_reviewed(version) -> Result[ApplyReceipt]`: load immutable proposal; reject missing/changed draft or blockers; derive the apply request from the trusted session and opened checkout; use `PermitVerifier` to check the recorded decision and issue a matching permit; reject mismatched authorization before calling `ChangeApplier`. The applier must validate permit origin and binding to its live root and atomically claim the trusted approval for mutation (tracked by approval decision, not by token alone) after preflight. The verifier cannot mint fresh mutation authority from an already claimed decision. `already_applied` is a lookup only when a verified receipt, same checkout, and final revision match. `ApplyReceipt` reports digest, status and resulting revision; other outcomes are `Err`. Fakes model issuance, claim and receipt handling. A claimed attempt without verified completion requires reconciliation or recovery; never retry by issuing another permit for the same decision. No production applier or apply command ships in 01.
5. Record required plan 05 behavior: under per-vault lock, check unresolved journals and identity/canonical Git state, all preimage UUID/byte hashes and destination absence immediately before operations, re-open anchored paths at mutation time and verify staged blob digests; reject intervening changes and external collisions conservatively, never reset Git or overwrite unrecognized bytes. Require an fsynced journal and recoverable preimages before mutation; each safe operation records durable progress; finish/revert only when observed bytes match a known state, stop as `RECOVERY_REQUIRED` and retain originals/backups for human resolution on divergence. Recovery may finish/revert only the exact authorized sequence and preimages, with explicit human recovery confirmation where a new write decision is needed; new edits require new approval. File-local atomic primitives do not make a multi-file atomic transaction. Do not implement that writer or journal here.

### Required Interfaces and Contracts

- Draft, rejection and approval are distinct; editing any included field creates a new proposal revision and requires fresh review. Malformed/forged metadata cannot confer authority. Replay may return `already_applied` only with verified matching receipt and final state; uncertain partial failure blocks another attempt.
- Same-UID malicious Python is outside this boundary. A downstream plugin/provider is a trusted registered adapter or separate untrusted process without canonical write capability; type privacy alone is not an OS security boundary.

### Requirement Evidence

Original Request UUID and approval constraints, §5–§6, §8 and architecture contract acceptance; index rows for proposed, approved, stale and interrupted behavior.

### Error Handling and Logging

`APPROVAL_REQUIRED` missing decision, `APPROVAL_INVALID` mismatched authorization, `STALE_REVISION` changed base, `DESTINATION_CONFLICT` existing target, `RECOVERY_REQUIRED` partial failure. Log state transition and safe reason with generated request ID; no raw digest of sensitive content, paths, approval tokens, actors or diffs.

### Tests

`tests/unit/test_changes.py`: golden v1 operation/changeset digest bytes; field-mutation properties for CRLF/raw bytes, reordered mappings/operations, omission reason, target absence, size mismatch and identity guard. `tests/unit/test_approval.py`: test missing/rejected decision, modified digest, wrong scope or session, same fingerprint/different inode after root substitution, no second mutation on permit replay or remint after claim, and lookup-only `already_applied` when the recorded final state still matches. Assert valid fake apply mutates memory once and busy/recovery-required propagate without retry.

### Acceptance Criteria

Hash format is deterministic, framework-neutral and detects changes to reviewed inputs; no use-case writer invocation occurs without an exact verified permit.

### Verification

`.venv/bin/python -m pytest -q tests/unit/test_changes.py tests/unit/test_approval.py`.

## Task 9: Enforce boundaries and exercise a fake compiler flow

### Intent

Keep downstream providers unable to bypass the approval edge through supported ports or composition.

### Implementation Steps

1. In `bootstrap.py`, build separate frozen compositions for read/analysis, interactive review and apply service. CLI uses only the read/information composition. Pass `ReviewGateway` only to the review use case; pass `PermitVerifier` and `ChangeApplier` only to the apply use case, via distinct wrappers so neither role gets the other's methods. Unconfigured providers return typed `UNAVAILABLE` when explicitly requested. The apply seam receives an applier through test injection only. Never export a writer to caches, source staging, planner or model.
2. `tests/architecture/test_write_boundary.py`: walk actual `src/knot_base` Python modules using AST; enforce layer import directions (absolute and relative imports) and the allowed holder of gateway/applier and any future writer implementation. Fail if any repository/provider surface except `ChangeApplier` exposes a canonical mutator; check composition has no writer outside the apply role. Guard adapter packages against direct canonical file mutations by requiring local-write adapters to receive a bounded XDG storage capability, never vault root handles; reserve any future canonical write primitives to a single writer subtree approved by 05. Include AST negative fixture modules in memory (forbidden import, raw filesystem write in provider, exported fake writer) and fail closed for reflection/dynamic import in adapter code. Test supported seams, without claiming AST is sandboxing.
3. `tests/integration/test_contract_flow.py`: take fixture bytes and hash → inert canned block → a fake compiler yields one in-memory draft and preservation mapping → test operator explicitly refuses or approves → fake applier records approved bytes in memory → fake index reads resulting revision. Use a read-only filesystem fixture as input; compare all original files/attachments by byte hash before and after every variant, and assert no adapter spy has a direct I/O write route. Index follow-up is only scheduled after apply success and rebuilt from authoritative test content. If stale, reject rather than feeding the new index from a proposal.

### Required Interfaces and Contracts

- Test-only approvals cannot be imported by installed code. Positive fake apply writes into a memory representation only. All supported persistent vault writes in later phases flow through one concrete applier, protected by the verified gate and preconditions.
- Phase-level verification covers all supported error states without new runtime CLI verbs or hard dependency on fixture content.

### Requirement Evidence

Original Request §1, §3, §6, §8 and approval acceptance; reconciliation rows on draft, denial, stale and approved fake flow.

### Error Handling and Logging

Architecture failures name import or capability and repository-relative source line; no vault content. Use application error codes for draft/authorization failures; log only fake event IDs and counts.

### Tests

Run the AST guard on package code and deliberately violating modules; assert read/analysis gets neither role, review cannot issue a permit or apply, and apply cannot record a human decision. Run allowed/denied/stale flow and verify fakes do not ship in the wheel. Task 10 extends the minimal test to the richer checked-in specimen.

### Acceptance Criteria

Negative contract tests catch supported bypass routes, and allowed adapter composition reaches the fake writer only through the verified gate.

### Verification

`.venv/bin/python -m pytest -q tests/architecture/test_write_boundary.py tests/integration/test_contract_flow.py`.

## Phase scope, performance and security

- In scope: value types, Protocols, allowlisted composition, validation, in-memory approval proof. Out of scope: real conversion, LLM or embedding implementations, canonical transaction engine, SQLite and graph production adapters.
- Set fixed foundation limits on proposal serialization: 1,000 operations, 10,000 mappings, 1 MiB canonical manifest; raw payloads held by hash reference. Hashing linear in bytes; manifests avoid loading whole vault content. A limit failure requests a smaller review batch without silent truncation.
- Risk: a provider accidentally acquires an authority or invisible write route; constrain construction and test negative imports and effects. Recovery, same-UID isolation and provider sandboxing are not implemented in this phase.
- Offline demonstration: `pytest -q tests/integration/test_contract_flow.py` shows approval required and a verified fake success while fixture hashes remain unchanged.

## Phase Completion Checklist

- Required ports, type checks, hash fixtures, architecture rules, and in-memory authorization flow pass.
- Verify no new dependencies, threads or services; mark completed Tasks in `index.md` only.
