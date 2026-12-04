# Knot Base — Foundation Architecture

## Purpose

This document fixes the ownership, trust and dependency model for the v1 program.
It is implemented by the foundation code in `src/knot_base` and expanded by later
plans without changing these boundaries.

## Layering

```text
                 +---------------------------+
                 |        cli / edges        |  argparse, output projection
                 +-------------+-------------+
                               |
                 +-------------v-------------+
                 |   application use cases   |  workflow, orchestration
                 +-------------+-------------+
                               |
                 +-------------v-------------+
                 |      ports (Protocols)    |  Provider contracts
                 +-------------+-------------+
                               |
                 +-------------v-------------+
                 |      domain values        |  stdlib-only, pure
                 +---------------------------+

  runtime/*  (Linux XDG, safe reads, diagnostics)  implement edges/ports
  bootstrap.py  is the only composition root
  adapters (future)  implement ports and import inward only
```

Dependency direction is enforced by `tests/architecture/test_write_boundary.py`:

- `domain` imports only the Python standard library and `knot_base.domain`.
- `ports` imports `domain` (and stdlib typing helpers).
- `application` imports `domain` and `ports`.
- `runtime` may import `domain`; it must not import adapters or application.
- `cli` and `bootstrap` are edges; only `bootstrap` binds concrete adapters.
- Providers and repositories never receive a vault root handle or an unrestricted
  filesystem writer.

## Ownership of durable data

| Data | Owner | Storage | Committed to Git |
|---|---|---|---|
| Canonical notes | `ChangeApplier` only | vault Markdown/YAML | yes |
| Attachments and originals | `ChangeApplier` (archive operation) | vault attachments / `.knowledge/originals/` | yes |
| Approved policy, decisions, relations, source mappings | `ChangeApplier` (metadata operation) | `.knowledge/` portable JSON | yes |
| Staged input | `SourceStore` | XDG data (unapproved) | no |
| Proposals and review drafts | `ProposalStore` | XDG data | no |
| Indices, caches, vectors | `GraphRepository` / `CacheStore` | XDG cache | no |
| Locks, recovery journals, queues | future writer/job runtime | XDG data | no |
| Logs and audit records | `AuditStore` | XDG state | no |
| Optional private results repo | future `CacheStore` backend | separate immutable Git repo | not authoritative |

The canonical vault always wins when runtime state lags or is lost.

## End-to-end contract

1. **Select and stage.** A user explicitly selects a local source. Bytes are hashed
   and staged under XDG data. Nothing is fetched unless the user has opted in.
2. **Parse inertly.** A bounded parser receives `SourceRef` and bytes, verifies the
   digest, and returns inert `ParsedDocument` blocks plus attachment references.
   There is no code execution, active HTML, external entity expansion or network I/O.
3. **Analyze.** Analyzers and graph extraction produce issues, evidence references and
   candidate relations. They may read the vault snapshot at a pinned `Revision`.
4. **Compile.** `KnowledgeCompiler` combines source evidence, the pinned revision and
   the policy digest into zero or more draft ChangeSets. It never mutates canonical
   content.
5. **Review.** A human sees the operation list, evidence coverage and preview derived
   from hashed proposal bytes. A blocking issue prevents submission.
6. **Authorize.** `PermitVerifier` checks the recorded review decision, the exact
   change digest, permission scope, trusted session challenge and the live checkout
   binding (fingerprint, device, inode). It issues an opaque in-process permit.
7. **Apply.** `ChangeApplier` is the sole canonical writer. It re-verifies permit origin
   and binding, claims the decision exactly once, checks preconditions and staged blob
   hashes, then writes with durable preimages and journaling (implemented by plan 05).
8. **Index.** Only after a successful apply may the disposable index be rebuilt from
   the new canonical revision.

## Worked example: splitting a long article

An existing note `History/Long Essay.md` is 60 KB and contains a table, an image
embed, a Mermaid diagram, inline formulas and citations.

- The compiler proposes `Create History/Part One.md` and `Create History/Part Two.md`
  plus `Archive` of the original into `.knowledge/originals/` (or an approved archive
  path), with `EvidenceMapping` entries for every block.
- A `Replace` of the original note is *not* silently used; a move/archive keeps the
  original bytes available. New notes get new UUIDv4 values.
- The reviewer inspects: every table cell, the image attachment reference, the
  diagram source, formulas, citation text and the omission list. Hashes prove bytes;
  the human judges meaning and editorial quality.
- On approval, the applier verifies the original preimage digest, destination absence
  and staged blob digests. It writes both notes, archives the original and records the
  mapping. A partial failure leaves `RECOVERY_REQUIRED` and retains preimages.
- If the base revision, Git HEAD, original UUID/bytes or destinations changed after
  review, the permit is invalid and a fresh proposal is required.

## v1 dependency graph (proposed coordination contract)

Only slot 01 exists in this repository today. Slots 02–08 are a proposed contract;
each must verify its actual predecessor artifacts before implementation.

| Slot | Depends on | Owns |
|---|---|---|
| **01** `v1-01-project-foundation-architecture` | — | Offline package/CLI, typed ports, guarded reads, approval proof, fixtures, ADRs |
| **02** Vault identity and Obsidian format | 01 | Read-only inventory, lossless metadata/ID diagnostics, migration drafts |
| **03** Sources and parsing | 01, 02 | Local staging, bounded inert parsers, provenance contracts |
| **04** Compiler and proposals | 02, 03 | Offline analysis, preservation mapping, typed restructure/link drafts |
| **05** Review, apply and recovery | 02, 03, 04 | Human confirmation, sole production writer, journal/recovery |
| **06** Rebuildable lexical and graph index | 02, 04, 05 | Vectorless search/graph, revision-tagged incremental rebuild |
| **07** Optional provider integrations | 03, 04, 06 | Opt-in embeddings/LLM, consent, inert output, offline baseline intact |
| **08** Local Git convergence and v1 qualification | 05, 06, 07 | Multi-device simulation, divergence handling, final acceptance |

## Architectural decisions

See `docs/adr/` for the records:

- `0001-cli-and-layers.md` — CLI-first edge, inward dependency direction.
- `0002-vault-identity-and-storage.md` — UUIDv4 notes, XDG runtime, Git ownership.
- `0003-approval-and-recovery.md` — staged ChangeSets, sole writer, recovery.
- `0004-provider-and-network-boundaries.md` — provider seams, no network by default.
- `0005-dependency-admission.md` — FOSS/license gate and provenance.

## Foundation limits

- Proposal manifest limits: 1,000 operations, 10,000 evidence mappings, 1 MiB
  serialized manifest. Larger work must be split into reviewable batches.
- `doctor` performs one bounded config read plus path metadata checks; it never scans
  notes, opens a socket or imports SQLite.
- A normal-user process cannot defend against same-UID malicious Python, a compromised
  kernel or deliberate vault edits. Those are documented residual risks.
