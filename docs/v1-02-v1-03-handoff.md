# v1-02 → v1-03 Handoff

v1-02 delivered read-only vault ingestion and identity drafts. No branch, worktree, PR or
push was created. The vault fixture bytes were not modified.

## Handed to v1-03

- `MarkdownDocument` / `MarkdownBlock` / `InlineRef` / `CoverageReport` in
  `src/knot_base/domain/markdown.py`, with parser `adapters/markdown_parser.py`.
- `DocumentTree` construction, segmentation, locators and versioned manifests in
  `domain/tree_builder.py`, `domain/segmentation.py`, `domain/manifest.py`,
  `domain/incremental.py`.
- Inventory and diagnostics contracts in `domain/vault.py`, `domain/diagnostics.py`,
  `domain/limits.py`; walker in `runtime/safe_walk.py`.
- Link/asset reports in `domain/links.py` and `application/links_report.py`.
- Identity findings and inert drafts in `domain/identity_report.py` and
  `application/identity_plan.py`.
- Content-addressed source staging and Markdown/HTML/text import in `domain/sources.py`,
  `adapters/source_store.py`, `adapters/importers.py`, `application/source_import.py`.
- Derived store, structural store, checkpoint and Git probe contracts in
  `adapters/derived_store.py`, `adapters/structural_store.py`, `domain/checkpoint.py`,
  `domain/git.py`, `runtime/git_state.py`.
- CLI: `kb vault inspect|parse|structure|ids`, `kb source import`.
- Limits, diagnostic codes, cache keys and the `no_apply` draft contract.

## Explicitly not handed to v1-03

- Typed cross-note graph edges and provenance mappings (v1-03 owns).
- Retrieval, chunking, lexical/semantic indexes (v1-04).
- Compiler and proposal generation (v1-04).
- Reviewed application, ChangeSets, ApplyPermit, recovery journal (v1-05).
- SQLite/FTS5 (blocked by license policy).
- Embeddings, LLM, network providers (optional, later).
- Obsidian UI/plugin (v2).

## Owner acceptance

Recorded 2026-12-07: the owner accepted the v1-02 handoff evidence for the v1-03
implementation run on `main`. This records formal acceptance of the handoff, not a claim
that the broader v1-02 roadmap milestone is complete; the roadmap checkbox remains open
pending the owner's milestone decision. No canonical bytes changed.

## Next command

`/aif-plan v1-03-knowledge-model-provenance` (exact plan ID; the older
`v1-03-sources-and-parsing` suggestion is superseded).
