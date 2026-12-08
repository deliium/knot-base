#!/usr/bin/env bash
# Reproducible, offline Linux verification for Knot Base.
#
# Usage:
#   unshare --user --map-root-user --net -- bash ci/check-linux.sh <platform> <wheelhouse>
#
# KB_PYTHON may point at the qualified interpreter. The runner must supply an
# operator-provisioned wheelhouse. No network access is performed.
set -euo pipefail

usage() {
  echo "usage: $0 <platform> <wheelhouse>" >&2
  exit 2
}

[ "$#" -eq 2 ] || usage
platform=$1
wheelhouse=$2
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

export LC_ALL=C.UTF-8
export LANG=C.UTF-8
export TZ=UTC
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-315532800}
export PYTHONNOUSERSITE=1
export PIP_CONFIG_FILE=/dev/null
export KB_EXPECT_INSTALLED=1
export KB_EXPECT_FTS5=${KB_EXPECT_FTS5:-1}
unset PYTHONPATH PYTHONHOME PIP_INDEX_URL PIP_EXTRA_INDEX_URL PIP_TRUSTED_HOST

python=${KB_PYTHON:-python3}
if ! command -v "$python" >/dev/null 2>&1; then
  echo "ERROR [CI] qualified Python interpreter is unavailable" >&2
  exit 2
fi

"$python" - <<'PY'
import socket
import sys
names = sorted(name for _, name in socket.if_nameindex())
if names != ["lo"]:
    print("ERROR [CI] network namespace prerequisite missing: " + ",".join(names), file=sys.stderr)
    raise SystemExit(1)
PY

scratch=$(mktemp -d "${TMPDIR:-/tmp}/knot-base-ci.XXXXXX")
cleanup() {
  rm -rf "$scratch"
}
trap cleanup EXIT

export HOME="$scratch/home"
export XDG_CONFIG_HOME="$scratch/xdg-config"
export XDG_CACHE_HOME="$scratch/xdg-cache"
export XDG_DATA_HOME="$scratch/xdg-data"
export XDG_STATE_HOME="$scratch/xdg-state"
mkdir -p "$HOME"
dist="$scratch/dist"
mkdir -p "$dist"
venv="$scratch/venv"

bash "$root/tools/bootstrap-offline.sh" "$platform" "$wheelhouse" "$venv" --sbom "$dist/dependencies.spdx.json"

if [ "$KB_EXPECT_FTS5" = "1" ]; then
  "$venv/bin/python" - <<'PY'
import sqlite3
import sys

try:
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute("CREATE VIRTUAL TABLE probe USING fts5(body)")
        connection.execute("INSERT INTO probe(body) VALUES ('ok')")
        if connection.execute("SELECT body FROM probe WHERE probe MATCH 'ok'").fetchone() != ("ok",):
            raise RuntimeError("fts5 probe returned no row")
    finally:
        connection.close()
except Exception:
    print("ERROR [CI] qualified interpreter does not expose SQLite FTS5", file=sys.stderr)
    raise SystemExit(1)
PY
fi

"$venv/bin/python" -m build --sdist --no-isolation --outdir "$dist" "$root"
sdist=$(find "$dist" -maxdepth 1 -name 'knot_base-*.tar.gz' -print -quit)
if [ -z "$sdist" ]; then
  echo "ERROR [CI] sdist was not produced" >&2
  exit 1
fi

mkdir -p "$dist/wheel-a" "$dist/wheel-b" "$dist/sdist-src"
"$venv/bin/python" -m build --wheel --no-isolation --outdir "$dist/wheel-a" "$root"
tar -xzf "$sdist" -C "$dist/sdist-src"
sdist_root=$(find "$dist/sdist-src" -maxdepth 1 -mindepth 1 -type d -print -quit)
if [ -z "$sdist_root" ]; then
  echo "ERROR [CI] sdist did not contain a project root" >&2
  exit 1
fi
"$venv/bin/python" -m build --wheel --no-isolation --outdir "$dist/wheel-b" "$sdist_root"

wheel_a=$(find "$dist/wheel-a" -maxdepth 1 -name 'knot_base-*.whl' -print -quit)
wheel_b=$(find "$dist/wheel-b" -maxdepth 1 -name 'knot_base-*.whl' -print -quit)
if [ -z "$wheel_a" ] || [ -z "$wheel_b" ]; then
  echo "ERROR [CI] wheel was not produced" >&2
  exit 1
fi
if [ "$(sha256sum "$wheel_a" | cut -d' ' -f1)" != "$(sha256sum "$wheel_b" | cut -d' ' -f1)" ]; then
  echo "ERROR [CI] direct and sdist-derived wheels are not byte-identical" >&2
  exit 1
fi
wheel="$wheel_a"
sha256sum "$wheel" > "$dist/wheel.sha256"
sha256sum "$sdist" > "$dist/sdist.sha256"

"$venv/bin/python" -m pip install --no-index --no-deps "$wheel"

"$venv/bin/ruff" check "$root/src" "$root/tests" "$root/tools"
"$venv/bin/ruff" format --check "$root/src" "$root/tests" "$root/tools"
"$venv/bin/python" -m mypy --strict "$root/src/knot_base" "$root/tests/fakes.py"

pkgdir=$("$venv/bin/python" -c "import knot_base, pathlib; print(pathlib.Path(knot_base.__file__).parent)")
KB_WHEEL="$wheel" KB_EXPECT_NETNS=1 "$venv/bin/python" -m slipcover \
  --branch \
  --fail-under 85 \
  --source "$pkgdir" \
  --json \
  --out "$dist/coverage.json" \
  -m pytest -q "$root/tests"

"$venv/bin/python" - "$dist/coverage.json" <<'PY'
import json
import sys

summary = json.load(open(sys.argv[1], encoding="utf-8"))["summary"]
if summary["covered_lines"] <= 0 or summary["covered_branches"] <= 0:
    print("ERROR [CI] coverage data is empty", file=sys.stderr)
    raise SystemExit(1)
PY

"$venv/bin/python" - "$pkgdir" <<'PY'
import base64
import hashlib
import importlib.metadata
import pathlib
import sys

purelib = pathlib.Path(sys.argv[1]).resolve()
import knot_base

module = pathlib.Path(knot_base.__file__).resolve()
assert module.is_relative_to(purelib), (module, purelib)
dist = importlib.metadata.distribution("knot-base")
entry = next(item for item in dist.entry_points if item.group == "console_scripts" and item.name == "kb")
assert entry.value == "knot_base.cli:main", entry.value
for file in dist.files or []:
    if str(file).startswith("knot_base/") and file.hash is not None:
        target = dist.locate_file(file)
        digest = base64.urlsafe_b64encode(hashlib.new(file.hash.mode, target.read_bytes()).digest()).rstrip(b"=").decode()
        assert digest == file.hash.value, str(file)
PY

"$venv/bin/python" -m pip check
KB_WHEEL="$wheel" KB_PLATFORM="$platform" KB_WHEELHOUSE="$wheelhouse" KB_EXPECT_NETNS=1 \
  "$venv/bin/python" -m pytest -q "$root/tests/integration/test_installed_cli.py"

for demo in 02 03 04 05 06 07 08; do
  KB_BIN="$venv/bin/kb" KB_PYTHON="$venv/bin/python" bash "$root/ci/check-v1-$demo.sh"
done

eval_json=$("$venv/bin/kb" eval run --bundle "$root/tests/fixtures/evaluation/v1" \
  --subset smoke --suite baseline --json)
eval_id=$("$venv/bin/python" -c 'import json,sys; print(json.load(sys.stdin)["result"]["run_id"])' <<<"$eval_json")
"$venv/bin/kb" eval report "$eval_id" --format json > "$dist/eval-report.json"

"$venv/bin/python" - "$dist/eval-report.json" "$pkgdir" <<'PY'
import hashlib
import json
import pathlib
import sys

receipt = json.load(open(sys.argv[1], encoding="utf-8"))["result"]
root = pathlib.Path(sys.argv[2]).resolve()
material = []
for path in sorted(root.rglob("*")):
    if path.is_file() and "__pycache__" not in path.parts:
        material.append((path.relative_to(root).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()))
payload = json.dumps(
    {"files": material}, ensure_ascii=False, sort_keys=True, separators=(",", ":")
).encode("utf-8")
digest = hashlib.sha256(payload).hexdigest()
assert receipt["build"]["package_digest"] == digest, (receipt["build"]["package_digest"], digest)
assert "traces" in receipt["checksums"] and "judgments" in receipt["checksums"]
PY

manifest_hash=$(sha256sum "$root/tests/fixtures/evaluation/v1/manifest.json" | cut -d' ' -f1)
wheel_hash=$(sha256sum "$wheel" | cut -d' ' -f1)
"$venv/bin/python" - "$dist/eval-evidence.json" "$manifest_hash" "$wheel_hash" "$dist/eval-report.json" <<'PY'
import json
import os
import pathlib
import sys

receipt = json.load(open(sys.argv[4], encoding="utf-8"))["result"]
evidence = {
    "schema_version": 1,
    "source_sha": os.environ.get("KB_SOURCE_SHA", ""),
    "wheel_sha256": sys.argv[3],
    "package_digest": receipt["build"]["package_digest"],
    "corpus_manifest_sha256": sys.argv[2],
    "run_id": receipt["run_id"],
    "outcome": receipt["outcome"],
}
pathlib.Path(sys.argv[1]).write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n", encoding="utf-8")
if not evidence["source_sha"]:
    print("WARN [CI] KB_SOURCE_SHA is unset; evidence record has no source revision", file=sys.stderr)
PY

if [ -n "${KB_EVIDENCE_DIR:-}" ]; then
  : "${KB_SOURCE_SHA:?KB_SOURCE_SHA is required for qualified release evidence}"
  : "${KB_ARCHIVE:?KB_ARCHIVE is required for qualified release evidence}"
  : "${KB_HOST_FAMILY:?KB_HOST_FAMILY is required for qualified release evidence}"
  gate_args=(
    --gate source-revision=PASS
    --gate artifact-closure=PASS
    --gate wheel-identity=PASS
    --gate installed-package=PASS
    --gate tests=PASS
    --gate lint=PASS
    --gate type=PASS
    --gate coverage=PASS
    --gate installed-cli=PASS
    --gate eval=PASS
    --gate spdx=PASS
  )
  for demo in 02 03 04 05 06 07 08; do
    gate_args+=(--gate "demo-v1-$demo=PASS")
  done
  "$venv/bin/python" "$root/tools/release_evidence.py" create \
    --source-sha "$KB_SOURCE_SHA" \
    --source-archive "$KB_ARCHIVE" \
    --wheel "$wheel" \
    --sdist "$sdist" \
    --installed-package-root "$pkgdir" \
    --dependency-spdx "$dist/dependencies.spdx.json" \
    --corpus-manifest "$root/tests/fixtures/evaluation/v1/manifest.json" \
    --eval-evidence "$dist/eval-evidence.json" \
    --eval-report "$dist/eval-report.json" \
    --host-profile "$platform" \
    --host-family "$KB_HOST_FAMILY" \
    --isolation user --isolation net --isolation mount \
    "${gate_args[@]}" \
    --output-root "$KB_EVIDENCE_DIR" \
    --forbid "$root" \
    --forbid "$XDG_CONFIG_HOME" \
    --forbid "$XDG_CACHE_HOME" \
    --forbid "$XDG_DATA_HOME" \
    --forbid "$XDG_STATE_HOME"
  cp "$dist/eval-evidence.json" "$KB_EVIDENCE_DIR/eval-evidence.json"
fi

echo "OK [ci] offline Linux gate passed for $platform"
