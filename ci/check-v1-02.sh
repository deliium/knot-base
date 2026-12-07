#!/usr/bin/env bash
# Read-only v1-02 offline smoke demonstration. No pytest, Ruff or mypy here.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KB_PYTHON="${KB_PYTHON:-$ROOT/.venv/bin/python}"
VAULT="$ROOT/tests/fixtures/rich-vault"
WORK="${TMPDIR:-/tmp}/kb-v1-02-demo.$$"
mkdir -p "$WORK"
export XDG_CACHE_HOME="$WORK/cache"
export XDG_DATA_HOME="$WORK/data"
export XDG_CONFIG_HOME="$WORK/config"
export XDG_STATE_HOME="$WORK/state"
trap 'rm -rf "$WORK"' EXIT

snapshot() {
  find "$1" -type f -print0 | sort -z | xargs -0 sha256sum
}

BEFORE="$(snapshot "$VAULT")"

"$KB_PYTHON" -m knot_base.cli vault inspect --vault "$VAULT" --json >/dev/null
"$KB_PYTHON" -m knot_base.cli vault structure --vault "$VAULT" --json >/dev/null
"$KB_PYTHON" -m knot_base.cli vault structure --vault "$VAULT" --json >/dev/null
"$KB_PYTHON" -m knot_base.cli vault ids --vault "$VAULT" --json >/dev/null

SOURCE="$WORK/source.md"
printf '# Demo\n\nBody\n' > "$SOURCE"
"$KB_PYTHON" -m knot_base.cli source import --file "$SOURCE" --dry-run --json >/dev/null

AFTER="$(snapshot "$VAULT")"
if [ "$BEFORE" != "$AFTER" ]; then
  echo "fixture bytes changed during the demonstration" >&2
  exit 1
fi

echo "v1-02 offline demonstration: OK"
