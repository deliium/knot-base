# Candidate qualification for evaluation tools

This page records the admission state of optional comparison candidates. A candidate is
not a runtime dependency unless a separate reviewed change adds its lock, licence ledger,
SBOM evidence and operator qualification. Missing evidence means **DEFERRED** or
**NOT TESTED**; no score is fabricated.

## Gate

1. **Scope and source** — exact project URL, release/tag, retrieval date.
2. **Licence** — SPDX/OSI or independently verified public-domain evidence for code,
   native libraries, weights, tokenizers and tooling; compatible obligations.
3. **Closure** — full native/transitive/tooling closure and offline installation.
4. **Maintenance** — supported Python/Linux versions and recent activity.
5. **Isolation** — read-only projections, no access to repository, home, labels or
   network by default; bounded subprocess, no shell and schema-validated stdout.
6. **Measurement** — a governed run with the frozen corpus, budgets, seed and hardware.
7. **Decision** — PASS, NO-GO or INSUFFICIENT EVIDENCE, recorded with a ruleset hash.

`assess_candidate` in `src/knot_base/application/eval_admission.py` implements the pure
status/decision gate. `paired_bootstrap_delta` and `assess_quality` add the seeded
topic-paired interval and sample/family gate; fewer than 30 paired questions or 10
families returns `INSUFFICIENT EVIDENCE`, never `PASS`.

## Candidate inventory

| Candidate | Scope | State | Reason |
|---|---|---|---|
| Native FTS5 baseline | Present production retrieval | **EVALUATED (baseline)** | v1-04 native lexical path; ADR 0009 public-domain SQLite/FTS5 admission. |
| Local document embeddings | Optional dense arm | **NOT TESTED** | No qualified offline model, tokenizer or weights are admitted. |
| Local reranker | Optional reranking | **DEFERRED** | Depends on a qualified dense/reranker artifact and measured gain. |
| QMD | External lexical/hybrid spike | **DEFERRED** | Exact release, hashes, transitive closure and offline setup not reviewed. |
| PageIndex | Vectorless tree selection (arm C) | **DEFERRED** | No reviewed offline adapter; PDF parsing is a separate concern. |
| Graphify / Cognee / LightRAG | Graph extractor spike (in that order) | **DEFERRED** | No qualified extractor; graph precision must be measured independently. |
| Docling | Structured import fidelity | **DEFERRED** | PDF/DOCX native support is not qualified; no artifact review yet. |
| MarkItDown | Structured import fidelity | **DEFERRED** | Same as Docling; compare only on matching supported formats. |
| OpenKB | Reference/comparison only | **NOT TESTED** | No interface overlap or measurable benefit established. |
| Graphiti / HippoRAG | Graph memory/reference | **NOT TESTED** | Heavy infrastructure; no measured advantage over bounded native graph. |
| RAPTOR-like clustering | Long-source clustering | **DEFERRED** | Consider only after L1/L2 long-source errors persist. |
| RAGAS | Optional faithfulness/context metrics | **DEFERRED** | Baseline must not import it; secondary metrics only. |
| Langfuse | Optional export | **DEFERRED** | Off by default; no hosted dependency permitted. |

`LICENSE-BLOCKED` is reserved for an established failed licence admission, not a guess.
No candidate currently has that status because none has completed an adversarial review.

## Adoption rules

From the v1-07 plan, frozen before held-out results:

- **Safety/rich fidelity**: zero unauthorized writes, leakage, unsupported claims, false
  links, protected numeric changes or exact table/figure loss on required fixtures.
- **General non-regression**: held-out primary grounded rate delta lower bound ≥ −2 pp;
  no increase in unsupported-answer or false-evidence rate.
- **Document embeddings**: paired gain ≥ 5 pp with lower bound > 0 and measured cost.
- **Reranking**: nDCG gain ≥ 5 pp with lower bound > 0; p95 ≤ 1.25× native.
- **Graph expansion**: multi-hop gain ≥ 5 pp, lower bound > 0, ≥95% labelled path
  precision; false links keep it disabled.
- **L2 tree reasoning**: long-source grounded-answer gain ≥ 5 pp, ≤2 local model calls
  per query, no worse cost per correct answer.
- **RAPTOR-like clustering**: only after persistent L1/L2 errors; ≥5 pp gain or ≥20%
  lower median context bytes with primary non-regression.

Paired uncertainty uses a seeded topic-family bootstrap (10,000 draws); fewer than 30
paired questions or 10 families is exploratory only. These are decision rules, not
measured results.
