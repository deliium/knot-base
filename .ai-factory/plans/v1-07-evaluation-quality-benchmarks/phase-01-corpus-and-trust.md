# Phase 1: Corpus and trust boundary

Plan: [index.md](index.md)  
Tasks: 1–2  
Depends on: upstream preflight in the index; execution is conditional on resolving the SQLite policy conflict.

## Objective

Produce a small reproducible public synthetic corpus and a larger held-out benchmark with reviewable labels and an isolation boundary between evaluation inputs and scoring.

## Current-Code Evidence

| Path | Symbols / artifacts | Reuse |
|---|---|---|
| `src/knot_base/domain/identity.py`, `domain/structure.py` | `NoteId`, `ContentHash`, `VaultRelativePath`, `SourceSpan`, `DocumentTree` | Stable UUID and half-open original UTF-8 byte spans; derived node IDs are disposable. |
| `src/knot_base/runtime/safe_read.py` | `open_root`, `read_regular` | Bound and pin reads; use existing guarded reads at the I/O edge. |
| `tests/fixtures/retrieval-judgments.json`, `tests/fixtures/knowledge-vault/`, `tests/fixtures/compiler-vault/` | Existing retrieval sanity judgments, approved knowledge with evidence, rich Atlas and PNG | Real repository integration evidence; existing judgments are development-only. |
| `tests/conftest.py`, `tools/fixture_manifest.py` | Test configuration and fixture-manifest tooling | Use existing deterministic Hypothesis profile and fixture conventions. |

## Files to Change

| Path | Action | Required change |
|---|---|---|
| `tests/fixtures/evaluation/v1/{manifest.json,queries-development.json,queries-heldout.json,judgments-development.json,judgments-heldout.json,JUDGMENTS.md,RIGHTS.md}` | Create | Versioned schema, split inputs, review records and rights inventory; `vault/`, `sources/` and `cases/` subtrees contain only synthetic inputs. |
| `src/knot_base/domain/evaluation.py`, `src/knot_base/adapters/eval_corpus.py` | Create | Immutable evaluation records; guarded loading, verification, and projections. |
| `tests/unit/test_eval_corpus.py`, `tests/property/test_eval_corpus_properties.py`, `tests/integration/test_eval_isolation.py` | Create | Schema, byte fidelity, leakage and immutable fixture checks. |

## Task 1: Define the corpus and sealed judgments

### Intent

Freeze versioned, human-checked evidence targets before examining held-out arm results.

### Implementation Steps

1. Author small smoke (8–12 notes, at least 12 questions) and medium held-out (30–50 notes, at least 60 questions) subsets, tagged in the manifest. Use separate source/topic families in each split, group translated/paraphrased questions by shared topic, and include distractors. Include short notes, deeply nested rich RU/EN notes, long tables, PNGs, Mermaid, fenced code, formulas, embeds/callouts/footnotes, original source bytes and approved typed relations. Label both conflicting claim versions and ask explicitly time-scoped and unresolvable questions. Include at least ten questions each with long-source, multi-hop and unsupported tags on medium; tags may overlap.
2. Author answer atoms, graded evidence and complete alternative hop chains independently of system outputs. Require a human checker to confirm answerability, spans, relation status/direction, version and asset hashes, record adjudication and approve the exact label digest before the held-out run. Keep publicly versioned labels logically sealed, not secret from repository readers; held-out data cannot be used to tune profiles. Freeze settings first; use a new split/revision when exposed or amended. Keep malformed UUID/link and missing asset cases in a separate mutations catalog so they do not invalidate the positive corpus.
3. Record creation method, copyright/rights holder, original asset provenance, redistribution permission and SPDX identifier where established in `RIGHTS.md`. Reuse repository fixtures as a separate development integration case without moving them or silently asserting new redistribution rights. No personal vault, downloaded sample or uncertain third-party image.

### Required Interfaces and Contracts

- `CorpusManifestV1`: `schema_version`, corpus ID/revision, subset memberships, sorted entries `{role, relative_path, size_bytes, sha256}`, and per-subset public and judgment digests. Derive each subset digest from a canonical JSON object containing corpus ID/revision, subset and its sorted entries for that projection (UTF-8, compact, sorted object keys, final LF, no floats). The public projection includes vault/source/query inputs; the judgment projection includes scoring labels only. Neither includes the manifest or review/rights records. Hash all listed file bytes verbatim, including CRLF. `JUDGMENTS.md` records the two subset digests and is itself listed by raw file hash under a review role; `RIGHTS.md` is listed under a rights role. Write the final manifest last; the installed registry pins its raw SHA-256. `manifest.json` is not an entry in its own inventory. A review edit changes the final manifest hash without recursively changing what the reviewer approved.
- `QueryV1`: stable opaque query ID, text, language, subset/tags and family ID. Worker projection carries only ID and text; scoring labels are separate. `JudgmentV1`: query ID; expected answer/abstain/ambiguous-with-reason; typed atoms (values/units/version); evidence groups with alternatives (`NoteId`, source namespace and ID/relative locator, content hash, start and end byte offsets, grade 1 or 2); permitted ordered relation paths (typed directed relation IDs plus endpoint UUIDs); optional compiler case keys. Refuse spans splitting UTF-8 characters, stale sources, dangling IDs and out-of-bounds ranges. Review record includes author/checker identifiers, verification method, date and digest of exact input/labels, with no private data.

### Requirement Evidence

- Original Request §§ HHKR 3, 5 and Required 1–2; ADR 0006 §§ Decision 1–4; `.ai-factory/RULES.md` synthetic fixture and stable identity rules. Developer smoke and held-out medium both verify against frozen bytes; stress cases carry separate manifests.

### Error Handling and Logging

- Unchecked/revised gold, unreadable evidence, invalid grading or unresolved redistribution blocks the affected corpus; no silent row drop. `DEBUG eval.corpus.check` records subset, schema and counts; `WARN` for rejected digests/roles (codes only).

### Tests

- `tests/unit/test_eval_corpus.py`: check human-review binding, contradictory versions and no-answer examples; validate grade, source hashes, dangling hops, wrong UUID variant/version and CRLF/RU byte slicing. Change a label, a public input and the review record separately: only the relevant subset digest changes for the first two; a review-only change invalidates the pinned manifest but leaves both reviewed digests intact. Use existing rich/knowledge artifacts in a development smoke with independently checked expected evidence.

### Acceptance Criteria

- Every medium question has a human-checked expected outcome and zero or more original byte targets appropriate to that outcome; stable hashes, rights and fixture inventory are independently verifiable.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_eval_corpus.py` — valid cohorts verify and invalid labels fail closed.

## Task 2: Isolate judgment data from workers

### Intent

Build a trust boundary before running any model, experiment or benchmark index.

### Implementation Steps

1. Load the manifest under a pinned fixture root in `adapters/eval_corpus.py`; use a closed role list, existing guarded file readers and strict schemas. The CLI accepts a corpus ID plus an absolute directory containing that exact admitted bundle, never a user vault selector. At composition, run `runtime.paths.validate_app_dirs` and `check_isolated` for the pinned bundle before creating any report, index, or scratch directory. Refuse equality or containment in either direction, including aliases after resolution. Validate ownership and pin the writable application roots using the existing derived-store guarded patterns; private worker subdirectories live under cache and never inside the supplied bundle. Apply the same checks to the worker's configured app roots versus its copied vault; the trusted coordinator manages a sibling layout so the copied vault is not nested inside a worker app root.
2. Make detached projections: fresh private inputs and index per arm/trial, containing only admitted vault/source bytes and normalized query input. Revalidate projected bytes before/after execution and verify the bundle has not changed before publication; gold stays out of retrieval/cache keys and prompts. A trusted compiler setup may prepare a separate synthetic Git checkout as specified in Phase 3; do not copy `.git` from the supplied bundle.
3. Verify listed label bytes against their hashes at admission without projecting or decoding their scoring contents. The scorer decodes the same verified bytes only after traces are fixed; accept from workers only schema-checked bounded results. For third-party executable or native model harness, phase 4 qualification must prove Linux filesystem isolation denies label/repo/home reads and networking by default; if unavailable, `NOT TESTED`. Trusted native worker receives only read/analysis capabilities, no permission to write canonical content. Stress copies use independent roots; test-only interactions are phase 3.

### Required Interfaces and Contracts

- `load_corpus(corpus_id, bundle_root, subset) -> Result[VerifiedCorpus]`; worker config is a public corpus projection plus `(query_id, text)`; `load_judgments(verified_corpus, split)` is evaluator-only. Hash over the allowlisted bytes and stable UTF-8 paths; validate total inventory (including referenced assets/sources). Explicit caps per manifest/file count/size; v1 ceiling: 1,024 files, 8 MiB per file, 64 MiB total, 256 queries, no compressed/executable input. No raw paths in receipts except relative synthetic locators.
- Reject symlinks, special/hard-linked files, traversal, duplicate or normalized colliding paths, unlisted data, unexpected schemas and changes during reads. Require safe, owner-private XDG publication using existing derived-store patterns; no `.git`, labels, private paths or ambient settings in worker input.

### Requirement Evidence

- Original Request §§ HHKR 4–5 and Required 2, 6, 10; project rules on offline, inert source contents and redaction. Golden canaries verify scorer-only visibility for native and optional worker modes; leaking or unverifiable isolation prevents scores.

### Error Handling and Logging

- Return typed invalid/stale/unavailable codes per `domain/results.py`; preflight rejection creates no worker or complete run. `DEBUG eval.corpus.projection` logs counts and opaque run ID only; `WARN eval.isolation.rejected` logs fixed reason. No prompts, labels, text or absolute paths.

### Tests

- TDD: `tests/property/test_eval_corpus_properties.py` generates permutations and invalid paths/ranges; equality for identical bytes, difference for single-byte edits. `tests/integration/test_eval_isolation.py` places distinct canaries in gold, ambient config and secret-like fixture metadata and asserts absence from admitted worker files, cache keys, outbound messages, logs and report; simulates source mutation and size cap. Exercise app roots inside the fixture, surrounding it and resolving through a symlink; reject before any write and prove fixture hashes are unchanged.

### Acceptance Criteria

- Only manifest-approved synthetic bytes reach the worker; same corpus and labels produce identical verified projections, with private labels excluded; no dependency added.

### Verification

- `.venv/bin/python -m pytest -q tests/unit/test_eval_corpus.py tests/property/test_eval_corpus_properties.py tests/integration/test_eval_isolation.py`.

## Phase Risks and Mitigations

- Public labels can bias developers: freeze arm settings against development only; report reviewer and held-out seal; revoke contaminated scores. Byte spans can drift: bind to exact bytes, do not normalize. No new runtime/license burden; check rights for every redistributed source/asset separately.

## Phase Completion Checklist

- Verify Tasks 1–2, no vault mutation, deterministic fixture projection, and bounded offline validation before updating the index ledger.
