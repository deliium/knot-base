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

"$venv/bin/python" -m build --no-isolation --outdir "$dist" "$root"
wheel=$(find "$dist" -maxdepth 1 -name 'knot_base-*.whl' -print -quit)
if [ -z "$wheel" ]; then
  echo "ERROR [CI] wheel was not produced" >&2
  exit 1
fi
sha256sum "$wheel" > "$dist/wheel.sha256"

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

echo "OK [ci] offline Linux gate passed for $platform"
