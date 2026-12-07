# Source Adapter Qualification: PDF and DOCX

Status: **DEFERRED** for v1-02. No PDF/DOCX parser is admitted.

## Candidate Table

| Candidate | Upstream license | SPDX | Transitive deps | Native requirements | Python | Model/network | Output | Fidelity | Resource cost | Maintenance |
|---|---|---|---|---|---|---|---|---|---|---|
| Docling | MIT (upstream project) | MIT | Large ML/document stack; must be frozen per release | Torch/OCR stack on some paths | 3.10+ | May download models; optional OCR | Markdown/JSON | Strong for tables/layout but heavy | High CPU/RAM | Active |
| MarkItDown | MIT | MIT | Moderate; optional extras | None for basic text | 3.10+ | Optional LLM/image paths | Markdown | Good text; table/image fidelity depends on extras | Low–moderate | Active |

Exact transitive versions, hashes and licenses were not evaluated in this offline
environment because no operator wheelhouse was provisioned. No candidate is installed.

## Fixture Plan (for a future gate)

A synthetic one-page PDF and DOCX would contain: one heading, a numeric table, one small
local image and one formula. Acceptance would assert heading order, every numeric cell,
the image reference and the formula text, with explicit source locators and coverage.

## Decision Gate

Adoption requires **all** of the following:

1. Every transitive component is OSI-approved and hash-pinned in the dependency ledger.
2. The adapter runs offline for the fixture with no model or service download.
3. Fidelity tests preserve heading order, table cell values, image references and formula
   text, with explicit locators and coverage.
4. No executable content or network capability is reachable from the import path.
5. The operator can produce the qualified wheelhouse and installed gate evidence.

## Decision

Decision: DEFER
