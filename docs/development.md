# Development

## Supported baseline

- Linux x86_64 (Debian/Ubuntu family and current Arch-derived distributions).
- CPython 3.12+; the qualified platform key is `linux-x86_64-cpython312`.
- No runtime third-party Python packages. Build/dev tools are pinned in
  `requirements/locks/` and reviewed in `requirements/licensing/`.
- No network is needed after the operator provisions the wheelhouse.

## Toolchain intake

Fetching artifacts is a separate maintenance action. A qualified person must:

1. Download exact wheels for the target platform.
2. Add one reviewed record per artifact (SPDX declared/concluded, OSI evidence,
   maintenance, obligations, hash) to `requirements/licensing/<platform>.json`.
3. Add one exact line per artifact to `requirements/locks/<platform>.txt`.
4. Run the gate against the wheelhouse before installing anything:

```bash
python3.12 tools/check_dependencies.py \
  --phase artifacts \
  --platform linux-x86_64-cpython312 \
  --wheelhouse /absolute/path/to/wheelhouse
```

5. Bootstrap an empty environment:

```bash
tools/bootstrap-offline.sh linux-x86_64-cpython312 /absolute/path/to/wheelhouse .venv
```

The script verifies private staged copies, creates the venv, installs with
`--no-index --require-hashes --only-binary=:all: --no-deps`, runs `pip check` and then
the installed-closure gate. It refuses to reuse a nonempty venv.

## Build and versioning

```bash
.venv/bin/python -m build --no-isolation --outdir dist
.venv/bin/python -m pip install --no-index --no-deps dist/knot_base-0.1.0-py3-none-any.whl
```

- Package version: PEP 440, currently `0.1.0`. The pre-v1 API is unstable; `1.0.0`
  follows all v1 gates.
- Wire/record schemas are versioned independently (`schema_version`). Do not infer a
  schema version from the package version.
- `kb version` reads `importlib.metadata.version("knot-base")`; there is no duplicate
  version literal.

## Static checks and tests

```bash
.venv/bin/ruff check src tests tools
.venv/bin/ruff format --check src tests tools
.venv/bin/python -m mypy --strict src/knot_base tests/fakes.py
.venv/bin/python -m pytest -q
```

Coverage uses SlipCover (Apache-2.0), not coverage.py, because coverage.py measurement
data uses SQLite and SQLite/FTS5 adoption is blocked by the OSI policy. The CI gate
enforces 85% branch/line coverage for the installed package. Property tests use a
deterministic Hypothesis profile (`derandomize=True`, no example database) registered in
`tests/conftest.py`, so CI runs are reproducible. On some CPython/pytest combinations
SlipCover may emit a branch-activation warning; the CI gate still requires non-empty line
and branch coverage data.

Tests include unit, property-based (`hypothesis`), integration, architecture and
installed-wheel checks. Fixtures are synthetic; no private corpus or network is used.
No IDE or editor integration is required; all checks run from the command line.

## Fixtures

`tests/fixtures/vault/` is a redistributable Obsidian specimen with synthetic UUIDv4
notes, rich Markdown, a PNG, a CRLF original and portable `.knowledge/` records.
`tests/fixtures/vault-manifest.json` records every expected byte hash.
`tests/conftest.py` copies fixture bytes into private temporary directories; tests never
write to the checked-in specimen.

`tests/integration/test_git_fixture.py` creates a local bare repository, seeds `main`,
clones two device-like checkouts with local transport only, and verifies identical note
bytes/UUIDs with distinct local fingerprints.

## CI

Run the offline gate inside a network namespace:

```bash
unshare --user --map-root-user --net -- \
  bash ci/check-linux.sh linux-x86_64-cpython312 /absolute/path/to/wheelhouse
```

It installs only the qualified closure, builds the wheel, installs it, runs Ruff, strict
mypy, SlipCover + pytest, verifies the installed origin/RECORD/entry point, checks
`pip check`, and runs the fresh-runtime CLI smoke. A network namespace is a required
prerequisite; the script fails if it is absent.

Runner environment variables:

- `KB_PYTHON` — qualified interpreter used for bootstrap/CI (default `python3`).
- `KB_WHEELHOUSE` — absolute operator-provisioned wheelhouse (CI argument).
- `KB_PLATFORM` — qualified platform key (CI argument and `/aif-implement`/CI metadata).
- `KB_WHEEL` — optional prebuilt wheel for the installed-CLI smoke test.
- `KB_EXPECT_NETNS=1` — asserts the runner sees only loopback interfaces.
- `KB_EXPECT_INSTALLED=1` — asserts the pytest process imports the installed package,
  not the checkout. `ci/check-linux.sh` sets this.
- `KB_EXPECT_SQLITE_ABSENT=1` — asserts the qualification interpreter does not expose
  `sqlite3`. `ci/check-linux.sh` defaults this to `1`; use a CPython build with
  `_sqlite3` disabled for the qualified runner.
- `KB_CHECKOUT`, `KB_STATE` — checkout and operator state directory for
  `ci/check-main.sh`; state is never committed.
- `KB_ARCHIVE` — source tarball actually extracted by `ci/check-main.sh`; the release
  evidence tool hashes these exact bytes.
- `KB_HOST_FAMILY` — required for qualified evidence (`arch` or `debian`); one envelope
  per host family is required before readiness is true.
- `KB_EVIDENCE_DIR` — private operator output root for immutable release envelopes.

## Release evidence and readiness

A single qualification envelope is diagnostic. Release readiness is true only when every
required gate is `PASS` for one `arch` host and one `debian` host, all bound to the same
source revision. `ci/check-linux.sh` publishes the envelope automatically when
`KB_EVIDENCE_DIR`, `KB_SOURCE_SHA`, `KB_ARCHIVE` and `KB_HOST_FAMILY` are set.

The same checks can be run explicitly on retained artifacts:

```bash
python tools/release_evidence.py create \
  --source-sha "$KB_SOURCE_SHA" \
  --source-archive "$KB_ARCHIVE" \
  --wheel "$WHEEL" --sdist "$SDIST" \
  --installed-package-root "$PACKAGE_ROOT" \
  --dependency-spdx "$SPDX" \
  --corpus-manifest tests/fixtures/evaluation/v1/manifest.json \
  --eval-evidence "$EVIDENCE" --eval-report "$REPORT" \
  --host-profile linux-x86_64-cpython312 --host-family arch \
  --isolation user --isolation net --isolation mount \
  --gate tests=PASS --gate lint=PASS --gate type=PASS \
  --output-root "$KB_EVIDENCE_DIR" \
  --forbid "$PWD"
python tools/release_evidence.py check --root "$KB_EVIDENCE_DIR" --json
```

`check` exits `0` only when the required gates and both host families are complete.
Missing, unrun or mismatched evidence stays `UNKNOWN`/`FAIL` and blocks readiness.

`ci/check-main.sh` is a template for a local systemd timer. Install a reviewed copy
outside the checkout, set `KB_CHECKOUT`, `KB_PLATFORM`, `KB_WHEELHOUSE`, `KB_HOST_FAMILY`
and `KB_STATE`,
and point `ExecStart` at the copy. It validates `main`, exports the exact commit with
`git archive`, runs the check in a namespace, records only the tested SHA/outcome under
operator state, and never pushes or creates branches. The optional timer runs every five
minutes without remote Git operations.

## Git discipline

- Work on the existing `main` branch.
- Do not create branches, worktrees, pull requests or automatically push.
- Keep commits local and incremental.
- Verify `git symbolic-ref --short HEAD` before committing.
- Runtime state, wheelhouses, coverage/SBOM artifacts and secrets stay out of Git.

## Logging and redaction

Development logs are verbose but structured and redacted. Logs go to stderr as one JSON
object per line with allowlisted event, operation and error fields. Never log prompts,
source bytes, secrets, absolute user paths, diffs or tracebacks at the user boundary.
`--verbose` enables debug records; public JSON output never includes logs.

## Dependency obligations

- Permissive licenses: retain notices/copyright/patent terms.
- Weak copyleft (MPL-2.0, LGPL-3.0): retain covered-file source and relinking/notice
  obligations. Current uses are development/build-only.
- Strong/network copyleft: not admitted.
- `NOASSERTION`, `LicenseRef-*`, unreviewed exceptions and non-OSI terms block.

See `docs/dependencies.md` for the candidate comparison template. PageIndex, QMD,
OpenKB, Cognee, Graphify, LightRAG, Graphiti, HippoRAG, Docling, MarkItDown and HTTP
clients remain unadopted candidates.

## v1-03 knowledge commands

Read-only typed graph and provenance:

```text
kb knowledge lint --vault ABS [--json]
kb knowledge resolve QUERY [--origin NOTE_UUID] --vault ABS [--json]
kb knowledge path FROM TO --vault ABS [--type KIND] [--direction out|in|both] [--json]
kb knowledge neighbors ENDPOINT --vault ABS [--direction out|in|both] [--json]
kb knowledge candidates ENDPOINT [--proposal-stdin] --vault ABS [--json]
kb knowledge provenance EVIDENCE_UUID [--excerpt] --vault ABS [--json]
kb knowledge export --vault ABS
kb knowledge check-import --vault ABS [--json] < envelope.json
```

These commands rebuild a bounded in-memory graph on every invocation; nothing is written
to the vault or XDG. The offline demo is `bash ci/check-v1-03.sh`. See
`docs/knowledge-model.md` for schema-v2 records, evidence trust boundaries and the
storage-neutral row contract.

## v1-05 compilation commands

```text
kb compile preview --vault ABS --note UUID [--json]
kb compile stage --vault ABS --note UUID [--consent HASH] [--json]
kb compile show --proposal ID --version N [--report|--note UUID] [--json]
```

`kb compile preview|stage|show` freezes one article or staged source, performs L0/L1
retrieval, chooses CREATE/ENRICH/LINK/RECONCILE/SKIP, renders exact source slices and
publishes a versioned local draft. It never writes canonical content. The offline demo is
`bash ci/check-v1-05.sh`; unit and integration coverage lives in
`tests/unit/test_compiler_*.py`, `tests/integration/test_compiler_cli.py` and the
`tests/fixtures/compiler-vault` RU/EN article. Optional inference is off by default and
requires a reviewed `[compiler.inference]` profile plus per-attempt `--consent`.
See `docs/compiler.md`.

## v1-04 retrieval commands

```text
kb index build --vault ABS [--rebuild] [--dense off|local] [--json]
kb search QUERY --vault ABS [--level l0|l1|l2|l3] [--limit N] [--graph] [--json]
kb graph path --from ENDPOINT --to ENDPOINT --vault ABS [--max-hops N] [--json]
```

`kb index build` alone writes derived state, under
`XDG_DATA_HOME/knot-base/retrieval/`; the vault is never modified. `kb search` and
`kb graph path` are read-only. The offline demo is `bash ci/check-v1-04.sh`; benchmarks
run with `.venv/bin/python tools/benchmark_retrieval.py --strategies lexical,l1,l1-graph`.
SQLite/FTS5 is an admitted public-domain component (ADR 0009); `doctor` must report
`fts5: ok`. Dense model artifacts remain operator-provisioned and `NOT TESTED` by default.

## v1-02 commands and cache layout

Read-only commands:

```text
kb vault inspect --vault ABS [--json] [--links] [--include-obsidian]
kb vault parse --vault ABS --path REL [--json] [--require-tree]
kb vault structure --vault ABS [--json] [--rebuild] [--prune]
kb vault ids --vault ABS [--json] [--write-drafts]
kb source import --file ABS [--media-type auto|markdown|html|text|pdf|docx] [--dry-run] [--json]
```

Derived state lives under `XDG_CACHE_HOME/knot-base/structural/...`; staged sources,
identity drafts and source manifests live under `XDG_DATA_HOME/knot-base/...`. Golden
manifests live in `tests/fixtures/expected/` and are rewritten only with
`UPDATE_GOLDEN=1`. Use a dedicated pytest `--basetemp` under `/tmp/opencode` to avoid the
shared-`/tmp` teardown warning. Offline demos are `bash ci/check-v1-02.sh` through
`bash ci/check-v1-06.sh`; they are smoke-level and do not replace the full gates.
`ci/check-v1-06.sh` stages a real compiler draft, reviews/diffs it, approves and applies
over a synthetic PTY operator, verifies preservation, finalises the journal, and runs
the recovery/fault and local Git-pull test files.

## v1-06 release qualification status

Local v1-06 verification is green, but the following release-only gates are **NOT RUN**
until an operator provisions artifacts:

```bash
.venv/bin/python tools/check_dependencies.py \
  --phase artifacts --platform linux-x86_64-cpython312 \
  --wheelhouse "$KB_WHEELHOUSE"
unshare --user --map-root-user --net -- \
  bash ci/check-linux.sh linux-x86_64-cpython312 "$KB_WHEELHOUSE"
```

This requires a reviewed offline wheelhouse, SBOM output, installed-wheel origin checks
and a network namespace. No release evidence is claimed from the local suite. The
first-party `CC0-1.0` public-release licensing question also remains open and is
separate from dependency admission.
