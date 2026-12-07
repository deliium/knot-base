# Dependency Admission and Licenses

Knot Base admits only components with reviewed OSI-approved licenses and a complete,
hash-pinned artifact closure. This document is the human rationale; the machine gate is
`tools/check_dependencies.py`.

## Policy summary

- Runtime project dependencies are **empty** in the foundation. The Python standard
  library (`venv`, `argparse`, `tomllib`, `hashlib`, `logging`, `sqlite3`, byte I/O) is
  the runtime. Official SQLite/FTS5 is admitted as verified public-domain software under
  ADR 0009; no package is added to the wheel closure.
- Build and development tools are pinned by version and SHA-256 per platform in
  `requirements/locks/<platform>.txt`; one reviewed record per artifact lives in
  `requirements/licensing/<platform>.json`.
- `artifacts` gate runs **before** any virtual environment or pip install. It inspects
  local wheel copies as data (ZIP metadata only), verifies hashes, platform tags,
  closure, bundled components and license records.
- `installed` gate runs **after** installation and before packaging/acceptance. It
  compares installed distribution versions, the required closure, and native `NEEDED`
  links against the approved records. It emits a deterministic SPDX 2.3 JSON inventory
  when `--sbom` is requested.
- Missing evidence, `NOASSERTION`, `LicenseRef-*`, unknown expressions, unreviewed
  `WITH` exceptions, expired maintenance evidence, non-OSI terms or hash mismatches
  fail closed.
- A generated SBOM is inventory, not proof of review.

## SPDX expression handling

| Form | Rule |
|---|---|
| `MIT`, `Apache-2.0`, `MPL-2.0`, `BSD-2-Clause`, `PSF-2.0` | Concluded expression must match after normalization. |
| `A OR B` | The ledger must record a reviewed `concluded` expression equal to one branch; the choice and rationale are documented. |
| `A AND B` | Every branch must appear in the concluded expression. |
| `X WITH exception` | The exception must be reviewed and `exception_reviewed: true` recorded. |
| `NOASSERTION`, `LicenseRef-*`, absent/unknown | Blocked. |

Obligation classes:

- **Permissive** (MIT, BSD-2-Clause, Apache-2.0, PSF-2.0): retain copyright, license
  and NOTICE/attribution; Apache-2.0 additionally preserves patent and change notices.
- **Weak copyleft** (MPL-2.0, LGPL-3.0): file-level or relinking obligations. MPL-2.0
  is used only by development tools (`hypothesis`, `pathspec`) and does not infect
  first-party code. `setuptools` vendors `autocommand` under LGPL-3.0; it is a
  development build backend, retained with license/source evidence.
- **Strong/network copyleft**: not admitted.

First-party `LICENSE` is **CC0-1.0**, a public dedication that is not OSI-approved. That
is a project-release question, not permission to admit non-OSI dependencies. No public
release claiming OSI licensing occurs in this plan.

## Compiler and optional inference

v1-05 adds no runtime package. Compilation uses the Python standard library, existing
FTS5 retrieval and the existing parser/provenance contracts. The optional HTTP adapter
uses CPython `http.client` and `ssl` over the platform TLS stack (PSF-licensed CPython;
OpenSSL 3 is Apache-2.0 when present) and sends only an explicitly authorized,
closed-schema chat-completions request. It is not required for local operation or tests,
and no model weights, SDK, hosted database or proprietary binary ship. Any future local
model runtime or library still needs exact hashes, SPDX/provenance, resource
qualification, full transitive closure and lock/SBOM updates before admission. The
first-party `CC0-1.0` release question remains separate from dependency qualification.

## SQLite / FTS5 admission

Official SQLite and its bundled FTS5 implementation are **public domain**, not
OSI-licensed. The owner revised the dependency rule on 2026-12-08 to admit
"OSI-approved open-source software **or independently verified public-domain software**";
see ADR 0009. `doctor` performs an in-memory FTS5 probe and reports `fts5: ok`, or
`failed/UNAVAILABLE` with an actionable environment requirement. The runtime uses only
Python's standard-library `sqlite3`; no proprietary extension is loaded.

This admission does not cover tokenizers, morphological analysers, embedding models,
native inference runtimes or hosted databases. Each still requires exact artifacts,
licence review, hashes and offline evidence. Russian suffix matching in the retrieval
index is a documented heuristic, not full morphology.

`coverage.py` remains excluded; SlipCover (Apache-2.0) is the selected coverage tool.

## Platform profile: linux-x86_64-cpython312

| Item | Evidence |
|---|---|
| Host family | Debian/Ubuntu and Arch-derived Linux, x86_64 |
| Interpreter | CPython 3.12.14 (`python3.12 -VV`), stdlib `venv` and `ensurepip` |
| Bootstrap | `pip 25.0.1` wheel bundled with the qualified CPython (`ensurepip._bundled`) |
| Native baseline | glibc, `libm`, `libpthread`, `libdl`, `librt`, `libgcc_s`, `libstdc++`, `ld-linux` |
| Shell/CI | Bash, Git, GNU tar, util-linux (`unshare`), systemd (optional timer) |
| Evidence path | this section and the lock/ledger pair |

The wheelhouse is operator-provisioned and not committed. Fetching and reviewing new
artifacts is a separate maintenance action. The gate never fetches from the network.

## Candidate comparison template

Before adopting any parser, embedding, LLM, retrieval, graph or HTTP tool, record:

| Field | Required answer |
|---|---|
| Exact upstream release | Version, commit/tag, release date, checksum |
| License | Declared and concluded SPDX, OSI evidence, bundled/vendored code |
| Maintenance | Recent releases, open security issues, supported Python |
| Resource bounds | CPU, RSS, disk and worst-case input behavior |
| Offline behavior | Fully offline? Optional network only? Data sent? |
| Typed seam | Which Protocol it implements; no authority or vault root handle |
| Security | Parser isolation, YAML/HTML/PDF handling, prompt-injection exposure |
| Compatibility | Permissive/weak copyleft obligations and redistribution impact |
| Test evidence | Deterministic offline tests, fixtures and failure modes |

PageIndex, QMD, OpenKB, Cognee, Graphify, LightRAG, Graphiti, HippoRAG, Docling,
MarkItDown and any HTTP client remain **unadopted candidates** until a later plan
qualifies them. No proprietary SDK or model binary is admitted.

## v1-02 source parser gate

No source-parser dependency is admitted by v1-02 unless
`docs/source-adapter-qualification.md` records `Decision: ADOPT` and the exact artifact
gate passes. The default is `Decision: DEFER`: PDF/DOCX import returns `UNAVAILABLE`.
Markdown, HTML and plain text use the in-repository stdlib parser and converters.
