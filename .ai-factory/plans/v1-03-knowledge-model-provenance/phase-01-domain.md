# Phase 1: Canonical domain and evidence

Plan: [index.md](index.md)
Tasks: 1–2
Depends on: v1-01/v1-02 preflight in the index; stop at design until satisfied.

## Objective

Represent knowledge separately from structural and provider records. Resolve evidence to exact, bounded, hash-checked bytes while preserving historical lineage.

In scope: domain types, anchoring, temporal and lineage invariants. Out of scope: storage IO, tree extraction, source fetching and graph traversal.

## Current-Code Evidence

| Path | Symbols / lines | Why it matters |
|---|---|---|
| `src/knot_base/domain/identity.py` | `NoteId`, `SourceId`, `ContentHash`, `VaultRelativePath`, `StructuralNodeId` | Existing disjoint identities; no path-derived note IDs |
| `src/knot_base/domain/records.py` | `SourceRef`, `ByteSpan`, `SectionLabel`, `EvidenceRef`, `Edge` | Existing port contracts are deliberately narrower |
| `src/knot_base/domain/structure.py` | `SourceSpan`, `DocumentTree`, `DocumentTreeEdge` | Existing UTF-8 offsets and derived topology |
| `src/knot_base/domain/markdown.py` | `LineIndex`; `domain/tree_builder.py`: `build_document_tree` | Use original bytes and existing tree builder |
| `docs/v1-01-existing-plan-and-implementation-retrofit.md` | Verified Contracts | Authority and safety gate |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/domain/knowledge.py` | create | Frozen note, claim, relation and publication values |
| `src/knot_base/domain/provenance.py` | create | Source, evidence, anchor and lineage values; pure evidence validation |
| `tests/unit/test_knowledge_model.py` | create | Domain invariants |
| `tests/property/test_provenance_anchors.py` | create | Byte-coordinate and stale-anchor properties |

## Task 1: Define typed knowledge and temporal status

### Intent
Provide one canonical model without breaking v1-01 callers.

### Implementation Steps
1. Define frozen, slotted values in `domain/knowledge.py`. Keep old `records.py`, `GraphRepository` and `KnowledgeRepository` signatures intact. Use distinct UUIDv4 types for claim, relation, evidence, decision, transformation and event IDs; reuse `NoteId`; retain `SourceId` as a separate namespace. Parse all UUIDs with the same canonical spelling checks as `NoteId`.
2. Define typed endpoints as `NoteEndpoint` or `ClaimEndpoint`. Project claim endpoints onto their owning note for navigation only; never conflate endpoint identities. Reject self-relations. Allow ordinary cross-reference cycles. Validate supersession as a directed acyclic graph in Task 4.
3. Keep relation status (`explicit`, `inferred`, `verified`, `rejected`), epistemic status (`asserted`, `uncertain`, `disputed`, `withdrawn`), and publication state (`unreviewed`, `accepted`, `rejected`) independent. Claim assertion origin is `human_statement`, `source_assertion`, or `agent_suggestion`; suggestions remain draft-only until re-authored/reviewed as a human statement or attributed source assertion.

### Required Interfaces and Contracts
- `Note(id, kind, title, path, snapshot_hash, aliases)` is a projection of Markdown; kinds `overview|concept|method|reference|trail|source`. `EntityAlias(note_id, label)` is scoped to its owning note. `KnowledgeTrail(note_id, steps)` holds ordered `(target_note_id, explanation, evidence_ids)`; no separate trail identity or viewer.
- `Claim(id, note_id, statement, origin, epistemic_status, evidence_ids, temporal, publication)`. `Relation(id, source, target, kind, status, epistemic_status, evidence_ids, temporal, publication)`. Kinds `references|supports|contradicts|depends_on|part_of|similar_to|derived_from|supersedes`. `supports`/`contradicts` require claim endpoints; `supersedes` requires claims on both ends, newer to older. Other kinds accept note or claim endpoints. All are stored as directed assertions; `contradicts` and `similar_to` are symmetric for traversal via a reverse explanatory step, with one stored record.
- `TemporalContext(observed_at, valid_from, valid_until, software, version)` has optional UTC timestamps (`YYYY-MM-DDTHH:MM:SS[.ffffff]Z`, parse and normalize), half-open validity, and paired nonempty software/version with exact matching (no version-range inference). If both validity bounds exist, require `valid_from < valid_until`; observation and validity are independent. Temporal context means the time of the assertion/observation, not author identity or an implicit clock.
- `Publication(state, decision_id)`; accepted/rejected requires a decision reference; unreviewed requires null. `Decision(id, subject_kind, subject_id, subject_digest, evidence_digests, endpoint_claim_digests, outcome, decided_at, actor_label, rationale)` records provenance, never authorization. Digest lists contain `{id, digest}` entries sorted by ID; `endpoint_claim_digests` is empty unless the subject is a relation with claim endpoints. Bind the accepted claim content and evidence, leaving decision authorship and timestamps as review provenance. `Policy(key, preserve_originals, human_approval_required, summary)` requires both booleans true; it cannot relax system constraints. Persisted approval/verification claims are validated in Task 4.

### Requirement Evidence
Original Request — HHKR scope 1–2 and Required scope 1, 3–5. `.ai-factory/RULES.md` — UUID, preservation and approval. Index reconciliation table covers proposed, published, stale and temporal combinations.

### Error Handling and Logging
Pure constructors raise fixed-message `ValueError` for invalid enum, ID, empty text, timestamp or mismatched states. No domain logging; callers report `knowledge_validation_failed` at DEBUG with code and record kind only. TDD for invalid IDs and unsupported state promotion.

### Tests
`tests/unit/test_knowledge_model.py`: every note/edge kind, disjoint ID namespaces, endpoint constraints, independent status combinations, equal/reversed times, malformed UTC, and software/version pairing.

### Acceptance Criteria
No changes to old ports; verified, inferred, rejected and disputed states cannot be mistaken for a write permit.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_knowledge_model.py tests/architecture/test_port_typing.py` — domain and existing typing checks pass.

## Task 2: Define anchored evidence and immutable lineage

### Intent
Keep exact originals and explain changes without pretending that a stale current anchor is still valid.

### Implementation Steps
1. Define `Source` by composition with `SourceRef`; namespace external/staged sources separately from note UUIDs. Model `Evidence` as tagged source-byte or note-structure anchors; never store excerpts as authority. Add ordered `TransformationMap` input/output mappings and immutable `ProvenanceEvent` references rather than rewriting evidence on restructuring.
2. Implement pure `validate_evidence(evidence, raw, tree, attachment_hashes)` in `domain/provenance.py`, with IO outside the domain. Compare snapshot digest before offsets; for note anchors require matching tree note ID and document hash, matching builder/parser version, existing node ID, and byte range contained by node. Recompute coordinates through `LineIndex` for UTF-8 text; require integral bounds and valid UTF-8 excerpt boundaries. Compare exact excerpt digest and verify each cited asset at its validated relative path.
3. Return separate current and historical outcomes. A replaced heading or moved byte range is `stale` for current evidence; if the immutable archive still has exact bytes, expose those as `historical`, never as current. For archived note snapshots reconstruct the tree against the original UUID using v1-02 only if its recorded version matches; otherwise retain raw provenance and report no structurally validated excerpt. Do not search for or silently reanchor matching text.

### Required Interfaces and Contracts
- `Source(ref, origin, archive_path, attribution, observed_at)`; origin discriminates a guarded vault path or a non-secret absolute HTTP(S) URI (no userinfo, query, or fragment; never fetch). Archive path is null or exactly `.knowledge/originals/sha256/<ref.content_hash>`. A SHA-256 mismatch is invalid; absent archive on another device is reported.
- `SourceAnchor(source_id, snapshot_hash, byte_span, section_label?)`; `NoteAnchor(note_id, node_id, snapshot_hash, span, tree_schema_version, parser_version, binding)` where `binding=current|archive`. `archive` explicitly binds the cited snapshot to the content-addressed original; `current` requires the UUID's current note to match for confirmed traversal even if a historical copy can be inspected. An optional structural heading or section label is descriptive; never substitute it for a byte range. `Evidence(id, anchor, excerpt_hash, attachments, attribution, confidence, temporal)`; confidence null or finite number in `[0,1]` with booleans rejected.
- `TransformationMap(id, inputs, outputs, operation, decision_id)` references evidence IDs in both directions; `operation=copy|split|merge|rewrite|archive`, retains input snapshots, and never asserts semantic equivalence. `ProvenanceEvent(id, event_kind, subject_kind, subject_id, occurred_at, evidence_ids, transformation_id, decision_id)` is an immutable observed/imported/transformed/reviewed/superseded record, with nullable map/decision and validated references. Claims and relations connect evidence to note UUIDs.
- `EvidenceCheck` states `current|historical|stale|missing|invalid`; text excerpt only on explicit inspection and at most 8 KiB; larger verified spans return metadata and explicit `excerpt_too_large`, never a purported exact truncated excerpt. Binary evidence can be verified by bytes, but cannot be displayed as text. Group reads and tree work by owning snapshot within each build pass; release bytes after validating that group's anchors. Keep the two independent guarded observation passes and cumulative caps defined in Task 4. Use existing `MAX_NOTE_BYTES`, `MAX_SOURCE_BYTES`, `MAX_HASH_BYTES`.

### Requirement Evidence
Original Request — HHKR scope 4, 6 and Required scope 2, 4. `docs/vault-format.md` — archive ownership. `docs/v1-02-v1-03-handoff.md` — structures and locators. Exact rename/edit/missing combinations are verified in this phase and Task 4.

### Error Handling and Logging
No logs inside pure validation. Caller logs `evidence_checked` at DEBUG with correctness state and counts; WARN on missing/stale/corrupt inputs via stable codes only. A byte/coordinate/hash mismatch is invalid; a current snapshot/version mismatch is stale; no best-effort offset use or file/network fallback.

### Tests
`tests/property/test_provenance_anchors.py`: deterministic Hypothesis cases for multibyte UTF-8 and CRLF, same headings in different UUID trees, note rename, changed heading, wrong digest, offset inside a codepoint, missing or changed image, archive fallback and invalid spans.

### Acceptance Criteria
Same note UUID and bytes survive a rename without weakening anchor validation; historical citations remain inspectable while stale current citations are flagged.

### Verification
`.venv/bin/python -m pytest -q tests/property/test_provenance_anchors.py tests/architecture/test_retrieval_boundaries.py` — offline property and capability checks pass.

## Phase Risks and Mitigations
- Status conflation: type and test each dimension separately. Offset drift: compare exact raw hashes and validated spans.
- Licensing: stdlib only; no Graphiti code, data or dependency adoption. Bounds above are enforced before indexing or excerpting.

## Phase Completion Checklist
- Verify both task commands; no vault writes, new package or structural schema change.
- Offline checkpoint: show identical heading names in two fixture trees resolving to distinct typed anchors.
- Update Tasks 1–2 in `index.md` only after verification.
