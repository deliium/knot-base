# Phase 2: Grounded semantic planning

Plan: [index.md](index.md)  
Tasks: 4–6  
Depends on: Phase 1 / Tasks 1–3

## Objective

Turn selected, source-aware topic groups into bounded, evidence-backed action candidates with an offline baseline and explicitly authorized optional inference.

## Current-Code Evidence

| Path | Symbols | Why it matters |
|---|---|---|
| `src/knot_base/application/retrieval_queries.py`, `domain/retrieval_index.py` | `RetrievalQueries.search`, `SearchOptions`, `SearchResponse` | `search` supplies generation, context, citations and partial status; `retrieve` alone drops those sidecars. |
| `src/knot_base/application/context_builder.py`, `domain/context.py` | `BudgetedContextBuilder.build_checked`, `ContextBudget` | Reuse bounded exact quotations and avoid parent-body duplication. |
| `src/knot_base/application/knowledge_queries.py`, `domain/knowledge.py`, `domain/provenance.py` | `resolve_entity`, `review_candidates`, claims, temporal context and `validate_evidence` | Reuse v1-03; evidence/candidates do not become confirmed graph facts. |
| `src/knot_base/ports.py`, `domain/records.py`, `bootstrap.py` | `LLMProvider.complete`, `LLMRequest`, `LLMReply`, `UnavailableLLMProvider` | Provider output is inert text; there is no production HTTP client or compiler provider configuration yet. |
| `src/knot_base/runtime/settings.py`, `docs/adr/0004-provider-and-network-boundaries.md` | `Settings.allow_remote`, explicit consent | Configuration enables eligibility; it does not authorize source disclosure. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `src/knot_base/application/compiler_retrieval.py`, `application/compiler_decisions.py` | create | Topic groups, v1-04 search, candidate extraction, resolution and decisions. |
| `src/knot_base/domain/compilation.py`, `application/compiler_inference.py`, `adapters/llm_http.py`, `runtime/settings.py` | modify / create | Typed inert suggestions; closed JSON contract, request authorization and profiles, bounded stdlib HTTP adapter. |
| `tests/unit/test_compiler_retrieval.py`, `tests/unit/test_compiler_decisions.py`, `tests/unit/test_compiler_inference.py`, `tests/fakes.py` | create / modify | Outcomes, budget and transport tests with no actual network. |

## Task 4: Retrieve exact evidence for topic groups

### Intent
Find related concepts and evidence without feeding entire documents or using broad inference to compensate for stale or missing data.

### Implementation Steps
1. Create `TopicGroup` and `GroundedTopic` in `domain/compilation.py`. Group v1-02 elements by heading and contiguous protected runs; preamble remains in overview. Classify table/code/formula/diagram/callout/sequence/reference/opaque groups using existing block/inline types and span/order. Make queries from bounded heading, approved alias and extracted keyword candidates in deterministic reading order. Keep original strings; use Unicode normalization/casefold only for comparison, then v1-04 tokenization. No arbitrary fixed-width chunking, full parent delivery or graph construction.
2. In `application/compiler_retrieval.py` call `RetrievalQueries.search` for L0 direct first, then L1 only when the candidate needs support/context. Use `RetrievalRequest.at` equal to the current view, `limit=5`, `context_tokens=1024`, `context_bytes=4096`, `context_characters=2048` per topic; verify `SearchResponse` generation and use exact `VerifiedCitation` and bounded context. Graph is off by default. With explicit `--graph`, use at most one bounded L1 confirmed graph expansion per ambiguous topic. The v1-04 remediation shares a budget across seeds and optionally filters lexical hits by origin, but graph hits are still appended after lexical filtering. Admit only in-scope hits and rebuild context from those candidates via `BudgetedContextBuilder.build_checked` if filtering changed the hit set; never send unfiltered `SearchResponse.context`. Use v1-03 bounded `GraphQuery` if temporal/kind selection is required. Cap at 24 total retrieval calls and mark uncovered topics explicitly. No automatic index rebuild, model escalation, dense model load or ranking changes.
3. Verify note/source UUID or typed source ID, span and digest against snapshot bytes; prefer qualifying original evidence over summaries and deduplicate overlapping ranges using existing context rules. Keep discovery status separate from evidence hits: record whether the unique normalized proposed title and any explicit aliases were checked using `resolve_entity`, the global lexical lookup ran at the current generation, and either input/lookup coverage or a requested expansion was partial/capped. Use origin-scoped lookups for disambiguation only; they do not count as a global duplicate check. Self hits ground the source but do not establish novelty. Oral/conversation text may supply quotes/hypotheses only. A successful empty search is distinct from `NOT_FOUND`/`STALE_REVISION`; cache reuse after a generation change requires regrounding.

### Required Interfaces and Contracts
`gather_grounded_topics(snapshot, search, policy) -> Result[tuple[GroundedTopic, ...]]`. Inputs are selected subject and explicit bounded options. Outputs carry topic key, evidence keys, confidence basis (`exact_alias`, `grounded_hit`, `unresolved`), revision/generation, and diagnostic/status, never ranking-as-proof.

### Requirement Evidence
Original Request → HHKR 1/5–6, Required Scope 1/5–6; v1-04 `Implementation Record`; index C1/C4–C6.

### Error Handling and Logging
Give rebuild guidance for missing/stale index; no staged draft as a fallback. DEBUG `compiler.retrieval` with requested/effective level, hit/citation counts and redacted latency; WARN stable partial/cutoff/abstention codes. Never log queries, excerpts or provider inputs.

### Tests
`tests/unit/test_compiler_retrieval.py` use typed search doubles for stale, unavailable, empty and partial states and a call/byte counter. Use `tests/retrieval_support.py` and existing v1-04 fixture for mixed RU/EN, minimal heading context and graph scope exclusion.

### Acceptance Criteria
Search evidence is exact and bounded, original evidence wins when verified, and uncertainty and infrastructure failure are observably different.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_compiler_retrieval.py tests/integration/test_retrieval_context.py`; expected: pass with no inference.

## Task 5: Choose semantic integration actions

### Intent
Make consolidation and conflict review explainable and prevent indiscriminate atomic-note generation.

### Implementation Steps
1. Add `ExtractedCandidate` and `TopicDecision` (`action`, subject key, source evidence, target UUID or slot, reason code, optional comparator and temporal context). Extract explicit attributed claims from supported source spans and topic suggestions from headings/section functions; call `resolve_entity` with origin where applicable. Use a pure offline default: preserve contiguous original prose and nominate a split only for a self-contained section with its own title, at least two substance blocks or one complete reference object, and useful cross-reference from the overview. Limit to eight new notes per draft. The model path only supplies suggestions to this same decision engine.
2. Evaluate ordered rules: `RECONCILE` for evidenced conflicting candidates on the same subject/property with overlapping or unknown validity (no automatic winner); `ENRICH` for unique exact resolution plus verified, relevant nonduplicate material; `LINK` for a uniquely identified relevant note with no new prose and a specific missing link; `SKIP` for duplicates, already-present links, ambiguity, incomplete checks or lack of standalone value. `CREATE` is a reviewable suggestion only when the source section qualifies, all required identity and global checks in Task 4 are complete, and no unresolved duplicate candidate remains. Flag an ambiguous exact title/alias or an indexed non-self note with verified matching heading/alias (normalized equality) as a possible duplicate; record UUIDs and cited matches. A nonempty ranked result alone does not establish duplication; an empty or self-only result can contribute to a complete check but does not establish novelty on its own. Partial coverage, a truncated required lookup, or budget exhaustion becomes `SKIP` with `duplicate_check_incomplete`, not proof of absence; keep the affected source contiguous in the overview. Non-overlapping validity intervals record distinct historical observations. Preserve source material for `SKIP` and `RECONCILE`; no candidate overwrites an existing factual statement.
3. Record origin as `original_evidence`, `source_author_opinion`, `generated_summary` or `inferred_relationship` with exact target/source spans; record explicit vs inferred separately. Verify each candidate reference against the trusted evidence table. Never emit confirmed `.knowledge` records, publish inferred relationships, or express numerical assertions solely from a generated summary. Suggestions for MOC/reference views/optional Mermaid are bounded linked derived material and have no influence on graph truth.

### Required Interfaces and Contracts
`decide_topics(snapshot, grounded_topics, suggestions=()) -> tuple[TopicDecision, ...]` is pure. Ambiguous normalized aliases or score ties do not resolve entities. Candidate order is source order then stable key; reason, candidate status and evidence list are deterministic. New slot identity is based on independently useful topic and role, not paragraph ordinal. Conversation-derived insights are review hypotheses.

### Requirement Evidence
Original Request → Goal, HHKR 1/5 and Required Scope 1/5–6; v1-03 portable claims/candidates/decisions; index C1/C3/C4.

### Error Handling and Logging
Reject forged or out-of-range evidence IDs, ambiguous automatic enrichments and unsupported generated assertions. DEBUG `compiler.decisions` with counts by action and reason; WARN conflict/ambiguity counts, no entity names or claim text.

### Tests
`tests/unit/test_compiler_decisions.py` covers all five actions, duplicate topic and alias, exact identity ambiguity, heading-match candidates, self-only/empty lookup with complete versus partial checks, budget exhaustion, dated overlapping and non-overlapping contradictions, mixed RU/EN, no standalone value, observation vs opinion, and inferred edges absent from canonical graph. Assert stable results with permuted retrieval input.

### Acceptance Criteria
The same inputs produce the same explainable actions, existing concept notes are preferred where appropriate, and no ambiguous link or inferred relation is published as fact.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_compiler_decisions.py`; expected: all action and negative cases pass.

## Task 6: Gate optional inference requests

### Intent
Offer replaceable OpenAI-compatible local and DeepSeek-compatible HTTPS inference while preserving an offline default and a closed trust boundary.

### Implementation Steps
1. Keep existing `LLMProvider.complete(LLMRequest) -> Result[LLMReply]`. Define an optional strict `[compiler.inference]` profile in `runtime/settings.py`: backend (`openai-local` / `deepseek`), base origin, model, explicit model revision, input/output limits, optional credential environment variable name, and conservative integer rate/cost ceilings for paid endpoints. Reject unknown keys, invalid ranges and mismatched protocols. `openai-local` only permits literal loopback origins (HTTP or HTTPS); remote `deepseek` requires explicit configured HTTPS origin, valid certificate and existing `allow_remote`. Append fixed `/v1/chat/completions` for local and `/chat/completions` to the explicitly configured DeepSeek API base, with at most a fixed `/v1` base suffix. Reject redirect, proxy use, embedded credentials, URL queries/fragments and model/base URL changes mid-run. Offline compilation never reads provider credential variables. No hosted fallback, auto-download or SDK.
2. In `application/compiler_inference.py` build up to two independent requests for unresolved topics from the same frozen L0/L1 context. No response may select a new query, reveal additional source, or change another request. Prepare the exact deterministic UTF-8 HTTP bodies in memory before any send. Exclude secrets/config/paths and redact configured literal secrets and known credential patterns; a changed excerpt is ineligible as an exact reference. For the explicit profile, the credential may be read locally to scrub its exact value from bodies during preview/stage; construct its authorization header only at the send boundary. Do not claim pattern redaction finds all sensitive text. The no-send preview shows eligible source/span identifiers, redaction counts, endpoint profile, budget and separate digest per first attempt and optional retry. Bind each digest to checkout/revision, profile/model revision, method, normalized endpoint and exact redacted body, caps, and attempt ordinal; exclude the authorization header. Require a supplied `--consent` for every uncached first attempt before any transport; retry requires its own supplied digest, a still-valid payload and remaining budget. Consume each attempt digest at most once per invocation, including loopback. Always recalculate on stage/resume; changed input/profile bytes require a new preview, unchanged requests still require explicit flags for new network work. A validated cache hit makes no call.
3. In `adapters/llm_http.py` use CPython `http.client` and `ssl` with an injected transport harness. POST a non-streaming chat-completions request with finite output cap, no tools/functions/URLs from the source or reply and no HTTP trace logging. Enforce absolute 10 s per attempt (cover name resolution, connect and read) and 30 s per invocation; use a single supervised, killable stdlib child for the transport with bounded in-memory IPC, no shell/external binary, and terminate/join it on timeout, cancellation or interrupt. Cap raw response at 64 KiB, prompt at 8 KiB, output at 1024 tokens and 4096 UTF-8 bytes; apply lower configured limits and a conservative preflight input estimate. At most one retry on timeout/429/502/503/504, only if already authorized and fully budgeted; never retry invalid JSON, auth failures or other 4xx. For paid profiles reserve configured worst-case billed rates including output/reasoning and retry before sending; disable profiles lacking enforceable output caps or complete pricing bounds, and document that local estimates are not a remote invoice guarantee. Commercially operated endpoints remain optional.
4. Validate envelope size/content type and one matching model reply, with no tool calls; locally validate an owned, versioned closed JSON Schema subset (object, array, string, integer, required, enum, fixed limits, `additionalProperties: false`). Keep schema and validator fixtures together in `src/knot_base/application/compiler_inference.py`; reject duplicate keys, non-finite numbers, excessive nesting, unknown fields/IDs, arbitrary paths and malformed Unicode. Only accept role and action suggestions, attributed hypothesis or prose annotations and referenced span keys; never accept asset payloads, raw Markdown operations, numerical edits, shell commands or canonical IDs as instructions. Use deterministic fake `LLMProvider` in tests only; offline CLI uses Task 5.

### Required Interfaces and Contracts
`build_inference_preview(...) -> InferencePreview`; `infer(preview, consent, budget, provider) -> Result[tuple[Suggestion, ...]]`. Keep the public `LLMRequest`/`LLMReply` contract unchanged. Bind the optional adapter to the authorized prepared body and attempt; test the body actually passed to the transport, not just a prompt or intermediate object. Malformed or unsupported predictions do not become decisions or successful cached results. The child receives only the bounded HTTP request and selected authentication value, with no vault handles, file paths or writer capabilities.

### Requirement Evidence
Original Request → Required Scope 2/8–9, HHKR 6 and network rules; ADR 0004; index C4–C6.

### Error Handling and Logging
Fail closed before transport for absent/mismatched consent or invalid settings. Controlled timeout, cancellation, invalid JSON/schema and auth diagnostics remain distinguishable; explicit provider failure never masquerades as successful compilation. DEBUG `compiler.inference` with attempt count, timing and budget tiers; WARN status class/stable category. Never log endpoint, credentials, body, sample excerpts, traceback or raw HTTP error.

### Tests
TDD in `tests/unit/test_compiler_inference.py`: zero sends on absent/bad/stale consent or a mismatch between preview and transport bytes; first-attempt-only consent does not retry; an authorized retry cannot exceed one attempt or substitute a different body; cached outcomes perform no send. Also test proxy bypass, redirects, loopback validation, credential redaction, malicious prompt/tool output, both provider envelopes, cancellation reaping the child, malformed/deep/oversize response and budget refusal. Use fake transport/child and no sockets in CI.

### Acceptance Criteria
Default compilation has no network path. Authorized profiles produce only bounded, locally checked suggestions and cannot create operations or invoke additional tools.

### Verification
`.venv/bin/python -m pytest -q tests/unit/test_compiler_inference.py tests/architecture/test_write_boundary.py`; expected: passes without a network or third-party package.

## Phase Risks and Mitigations

- Retrieval scope and uncertainty: post-filter graph results; keep partial and abstention flags in the decision input; do not use approximate hits to authorize edits.
- Latency, disclosure and licensing: bounded calls/context, explicit consent and isolated HTTP worker. CPython `http.client`/`ssl` and the platform TLS stack only; check official PSF and when applicable platform OpenSSL (Apache-2.0 for OpenSSL 3), SPDX and maintenance against the qualified interpreter; no runtime package or hosted requirement. Any newly recommended local runtime or model needs separate version/hash/license and resource qualification before adoption.

## Phase Completion Checklist

- Tasks 4–6 satisfy acceptance and pass Linux verification.
- Update only the matching task checkboxes in `index.md` after verification.
