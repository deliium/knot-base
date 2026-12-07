# Retrieval adapter qualification

This record separates what is implemented and measured locally from what remains
unqualified. Nothing here grants a third-party tool vault access, canonical write
authority or mandatory network use.

## Status summary

| Candidate | Role | Status | Missing evidence |
|---|---|---|---|
| SQLite FTS5 (stdlib) | lexical/structural index | **Admitted (ADR 0009)** | none for local use; qualified wheelhouse/network-namespace run still pending |
| `intfloat/multilingual-e5-small` ONNX CPU | optional local embeddings | **NOT TESTED** | operator-provisioned weights/tokenizer, exact hashes/licences, native inference runtime, CPU/RSS/time measurements, network-isolated run |
| QMD | external ranker comparison | **NOT TESTED** | pinned release, exact licence/closure, process isolation, ranking/latency/RSS evidence |
| PageIndex | future L2 source-level branch selection | **NOT TESTED / design only** | licence and interface review; not part of the canonical vault hierarchy |

No candidate above is imported, installed, downloaded or executed by the default CLI.

## Dense profile requirements

The adapter code (`adapters/local_embeddings.py`, `adapters/vector_store.py`) exists and is
tested with injected fake inference only. To report a real dense pass, an operator profile
must provide:

- a manifest under `XDG_DATA_HOME/knot-base/models/multilingual-e5-small/` with exactly the
  admitted keys, profile id, model id/version, 384 dimensions, mean pooling, L2
  normalization, `query: `/`passage: ` prefixes, local runtime, `MIT` licence id and a
  bounded list of artifacts;
- every artifact as a regular owner-owned file with exact size and SHA-256;
- a qualified, self-contained CPU inference function (no remote code, no pickle, no
  dynamic custom operators, no network);
- caps: batch 16, 512 model tokens, 5 s query timeout, 1 GiB RSS, 500 MiB model assets;
- reproducible query embeddings, manifest publication after all vectors exist, and a
  measured benchmark of `raw-leaf-v1` versus `heading-leaf-v1`.

Until then `kb search --dense local` falls back to vectorless results with
`SEMANTIC_UNAVAILABLE`.

## QMD spike plan (not executed)

1. Pin the candidate release and record licence, maintenance, artifact hashes and native
   closure.
2. Export a bounded synthetic projection with opaque handles and plain text; never a real
   vault path or private corpus.
3. Run the candidate in an isolated process with no vault handle and no network.
4. Accept at most 100 hints, unique one-based ranks and finite scores. Map handles back to
   existing grounded units; ignore unknown handles.
5. Measure ranking quality, latency, RSS and index disk. Report `NOT TESTED` if any
   prerequisite is missing.

The seam (`ports.QmdCandidateProvider`, `application/retrieval_candidate_hints.py`) is
candidate-only: hints cannot become citations, relations, trust labels or write requests.
The default composition never constructs an adapter.

## PageIndex position

PageIndex remains a possible future L2 experiment over bounded tree views, not the
canonical representation of the vault. Document hierarchy is already provided by v1-02's
`DocumentTree`; no second all-vault hierarchy is introduced.

## Honest reporting rules

- A fake provider, in-memory prototype or injected function is never reported as a real
  embedding qualification.
- An unavailable artifact is `NOT TESTED`, not a passing result.
- Local tests passing does not mean the wheelhouse/network-isolation gate passed.
