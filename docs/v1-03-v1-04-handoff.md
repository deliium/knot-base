# Handoff — v1-03 knowledge model to v1-04 hybrid retrieval

Date: 2026-12-08
Branch: `main`
Status: owner-approved handoff for the v1-04 implementation run

## Owner decisions (recorded 2026-12-08)

The project owner resolved the three preflight decisions for
`v1-04-hybrid-knowledge-retrieval`:

1. **Predecessor handoff** — approved subject to verification. Missing handoff
   documentation is not a blocker when implementation and tests establish compatibility;
   missing capabilities must be reported, not fabricated.
2. **Retrieval/index ownership** — v1-04 owns retrieval orchestration, lexical FTS5 search,
   retrieval-facing structural indexes, optional semantic search, context assembly and
   retrieval-specific index migrations. It reuses v1-02 tree/manifests and v1-03 graph and
   provenance; it does not create competing models or mutate canonical knowledge.
3. **SQLite/FTS5 licensing** — official SQLite and its bundled FTS5 are admitted as
   independently verified **public-domain** software. Policy is now "OSI-approved or
   verified public-domain". No proprietary extension is adopted. See ADR 0009.

## Predecessor verification matrix

| Contract | Evidence inspected | Result |
|---|---|---|
| v1-01 typed identity/Result/ports/composition | `domain/identity.py` (`NoteId`, `ContentHash`, `Revision`, `VaultFingerprint`, `StructuralNodeId`), `domain/results.py`, `ports.py`, `bootstrap.py` | Present and functional. Retrieval consumes the existing types and adds no writer capability. |
| v1-01 guarded reads/XDG | `runtime/safe_read.py`, `runtime/paths.py`, `adapters/knowledge_reader.py`, `adapters/derived_store.py` | Present. The FTS adapter is bound to an XDG data path and receives no vault handle. |
| v1-01 HHKR contracts | `domain/structure.py`, `domain/indexes.py`, `domain/retrieval.py`, `domain/context.py` | Present. `DocumentTree`, `RetrievalCandidate`, `ContextBudget` and adaptive levels are reused; new values extend rather than replace them. |
| v1-02 inventory/IR/tree/links/assets | `application/structure.py`, `domain/tree_builder.py`, `domain/segmentation.py`, `domain/manifest.py`, `adapters/markdown_parser.py`, `adapters/vault_scan.py` | Functional. The retrieval view consumes `DocumentTree`, exact note bytes, frontmatter and observed asset hashes; it does not re-parse or duplicate the tree builder. |
| v1-02 fixture evidence | `tests/fixtures/rich-vault`, `tests/fixtures/expected/atlas.manifest.json`, `tests/fixtures/vault` | Hash-pinned fixtures are exercised read-only. |
| v1-03 knowledge/provenance | `domain/knowledge.py`, `domain/provenance.py`, `domain/knowledge_codec.py`, `application/knowledge_snapshot.py`, `application/knowledge_queries.py` | Functional. Notes, claims, evidence, temporal context, decisions, trails and exact-copy mapping are reused. |
| v1-03 graph | `domain/knowledge_graph.py`, `adapters/knowledge_graph.py` | Functional confirmed-only adjacency. v1-04 adds bounded expansion/path helpers and a degree cap without changing legacy path results. |
| v1-03 portable fixtures | `tests/fixtures/knowledge-vault/.knowledge/**` | Loaded and validated; the checked-in `copy` mapping remains a non-qualifying example because its excerpt hashes differ. |

## Verification run (2026-12-08, local `main`)

| Check | Result |
|---|---|
| `pytest -q` (temp basetemp, no cache) | 625 passed, 2 qualification-only skips |
| `bash ci/check-v1-02.sh` | OK |
| `bash ci/check-v1-03.sh` | OK |
| `bash ci/check-v1-04.sh` | OK |
| Ruff lint/format | clean (151+ files) |
| strict mypy | clean (73 source files) |
| FTS5 runtime probe | `doctor` reports `fts5: ok`; the offline demo creates and queries a virtual table |
| Qualified wheelhouse / network-isolated `ci/check-linux.sh` | **NOT RUN** — no operator wheelhouse; this remains a release gate, not local acceptance |

The v1-02 and v1-03 roadmap checkboxes remain owner milestone decisions. This handoff
records compatibility evidence for the v1-04 run only and does not close either milestone.
