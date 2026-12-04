# ADR 0004 — Provider seams and network boundaries

- Status: Accepted
- Date: 2026-12-04

## Context

Parsing, LLM calls, embeddings, retrieval and graph extraction should be replaceable.
Some optional providers may use a network; the baseline must work fully offline.

## Decision

- Provider capabilities are `typing.Protocol`s in `ports.py`: `VaultRepository`,
  `DocumentParser`, `SourceStore`, `KnowledgeRepository`, `GraphRepository`,
  `GraphExtractionProvider`, `RetrievalProvider`, `EmbeddingProvider`, `LLMProvider`,
  `KnowledgeCompiler`, `ProposalStore`, `ApprovalGateway`, `ChangeApplier`,
  `CacheStore`, `JobRunner`, `AuditStore`.
- Every call returns `Result[...]`; data-heavy calls take explicit limits or bounded
  batches.
- `LLMProvider` receives bounded, versioned text and returns inert text. Its request
  has no tool, path, command, credential or permission fields.
- Default execution is offline. Configuration may record `allow_remote = true`, but
  that alone performs no I/O; each future provider request needs explicit consent.
- No provider implementation, network client or SQLite adapter ships in the foundation.
- Fakes are test-only and must not be importable from the installed package.

## Rejected alternatives

- **Requiring a hosted LLM or embedded database.** Violates local-first/FOSS policy and
  breaks offline tests.
- **A universal `dict` transport.** Hides contract drift and weakens typing.
- **Treating a configured key or URL as consent to transmit data.** Ambiguous and
  unsafe.

## Consequences

- Later plans can add adapters without changing domain or application code.
- Optional providers can be absent; explicitly requesting one returns `UNAVAILABLE`.
- `bootstrap.py` wires separate read/analysis, review and apply bundles.

## Evidence

`ports.py`, `bootstrap.py`, `tests/architecture/test_write_boundary.py`,
`tests/architecture/test_port_typing.py`, `tests/integration/test_contract_flow.py`.
