# ADR 0003 — Staged ChangeSets, sole writer and recovery

- Status: Accepted
- Date: 2026-12-04

## Context

LLMs and parsers can be wrong. A persistent knowledge write that silently overwrites,
renames, summarizes or deletes evidence is unacceptable. Analysis is cheap to redo;
lost source material is not.

## Decision

- Every durable write is expressed as an immutable, typed `ChangeSet` containing
  `Create`, `Replace`, `Move`, `Archive` or `PublishMetadata` operations, evidence
  mappings and issues.
- Drafts carry no authority. A human reviews the exact proposal digest, permission
  scope and checkout binding. Approval is an in-process, single-claim permit; it is not
  a serializable token and cannot be reconstructed.
- `ChangeApplier` is the only canonical mutation port. It verifies permit origin,
  binding and staged blob hashes; checks base revision, Git HEAD, UUID/byte preimages
  and destination absence; then journals and writes.
- A partial or uncertain failure becomes `RECOVERY_REQUIRED`. Recovery may finish or
  revert only the exact authorized sequence and known preimages. New edits require a
  new proposal and approval.
- Replaying an approved decision may return `already_applied` only when a verified
  receipt, the same checkout and the expected final revision match. Otherwise it is an
  error, never a second mutation.
- Original material is immutable. Archiving retains bytes; no permanent delete.
- File-local atomic operations do not make a multi-file transaction.

## Rejected alternatives

- **Direct model or parser writes.** Unreviewable, unbounded authority.
- **A single overwrite primitive.** Cannot express preservation, moves or conflicts.
- **Auto-retry after partial failure.** Risks duplicate or inconsistent writes.
- **Storing approval as a JSON token or environment variable.** Replayable and
  forgeable across sessions/devices.

## Consequences

- Plan 01 ships only contracts, fakes and an architecture guard. The production writer,
  lock, journal and recovery engine are plan 05.
- Users must approve semantic/editorial changes; hashes only prove bytes.

## Evidence

`domain/changes.py`, `application/workflow.py`, `tests/unit/test_changes.py`,
`tests/unit/test_approval.py`, `tests/integration/test_contract_flow.py`. Downstream
gates: 05 writer/recovery, 08 divergence.
