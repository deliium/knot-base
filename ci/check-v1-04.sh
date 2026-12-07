#!/usr/bin/env bash
# Read-only v1-04 offline demonstration: derived index, grounded search and graph paths.
# No pytest, Ruff, mypy, model weights or network here.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KB_PYTHON="${KB_PYTHON:-$ROOT/.venv/bin/python}"
KNOWLEDGE="$ROOT/tests/fixtures/knowledge-vault"
RICH="$ROOT/tests/fixtures/rich-vault"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/kb-v1-04-demo.XXXXXX")"
export XDG_CACHE_HOME="$WORK/cache"
export XDG_DATA_HOME="$WORK/data"
export XDG_CONFIG_HOME="$WORK/config"
export XDG_STATE_HOME="$WORK/state"
export HOME="$WORK/home"
mkdir -p "$HOME"
trap 'rm -rf "$WORK"' EXIT

snapshot() {
  find "$1" -type f -not -path '*/.git/*' -print0 | sort -z | xargs -0 sha256sum
}

assert_json() {
  "$KB_PYTHON" -c '
import json
import sys

payload = json.load(sys.stdin)
value = payload
for key in sys.argv[1:]:
    if isinstance(value, list):
        value = value[int(key)]
    else:
        value = value[key]
print(json.dumps(value, ensure_ascii=False, sort_keys=True))
' "$@"
}

BEFORE_KNOWLEDGE="$(snapshot "$KNOWLEDGE")"
BEFORE_RICH="$(snapshot "$RICH")"

# The graph path must work before any lexical index exists.
PATH_JSON="$("$KB_PYTHON" -m knot_base.cli graph path \
  --from 20000000-0000-4000-8000-000000000001 \
  --to 20000000-0000-4000-8000-000000000003 \
  --vault "$KNOWLEDGE" --json)"
if [ "$(printf '%s' "$PATH_JSON" | assert_json result state)" != '"found"' ]; then
  echo "expected a found graph path before index build" >&2
  exit 1
fi
if [ -e "$XDG_DATA_HOME/knot-base/retrieval" ]; then
  echo "graph path must not create a retrieval index" >&2
  exit 1
fi

BUILD_JSON="$("$KB_PYTHON" -m knot_base.cli index build --vault "$KNOWLEDGE" --json)"
UNITS="$(printf '%s' "$BUILD_JSON" | assert_json result units)"
if [ "$UNITS" = "0" ]; then
  echo "index build produced no units" >&2
  exit 1
fi

SEARCH_JSON="$("$KB_PYTHON" -m knot_base.cli search 'Measurement overview' \
  --vault "$KNOWLEDGE" --limit 3 --context-tokens 512 --json)"
if [ "$(printf '%s' "$SEARCH_JSON" | assert_json result status)" != '"ok"' ]; then
  echo "expected a grounded search result" >&2
  exit 1
fi
"$KB_PYTHON" - "$SEARCH_JSON" <<'PY'
import json
import sys

payload = json.loads(sys.argv[1])["result"]
hits = payload["hits"]
assert hits, payload
for hit in hits:
    citation = hit["citation"]
    assert citation["note_hash"] and citation["note_id"], citation
    assert citation["end_byte"] > citation["start_byte"], citation
assert payload["context"]["rendered"], payload["context"]
assert payload["effective_level"] == "L1_STRUCTURAL", payload
PY

# A deep RU section must return its own slice plus minimal heading context.
"$KB_PYTHON" -m knot_base.cli index build --vault "$RICH" --json >/dev/null
DEEP_JSON="$("$KB_PYTHON" -m knot_base.cli search 'Калибровка' \
  --vault "$RICH" --limit 3 --context-tokens 512 --json)"
"$KB_PYTHON" - "$RICH" "$DEEP_JSON" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
payload = json.loads(sys.argv[2])["result"]
hits = payload["hits"]
assert hits, payload
target = next(
    hit for hit in hits if hit["citation"]["note_id"] == "22222222-2222-4222-8222-222222222222"
)
span = target["citation"]
raw = (root / span["path"]).read_bytes()
text = raw[span["start_byte"] : span["end_byte"]].decode("utf-8")
assert "Калибровка" in text, text[:200]
rendered = payload["context"]["rendered"]
assert "Калибровка" in rendered
assert len(rendered.encode("utf-8")) < len(raw)
PY

NO_EVIDENCE_JSON="$("$KB_PYTHON" -m knot_base.cli search 'zzzz-no-such-token' \
  --vault "$KNOWLEDGE" --json)"
if [ "$(printf '%s' "$NO_EVIDENCE_JSON" | assert_json result status)" != '"abstained"' ]; then
  echo "expected an explicit abstention" >&2
  exit 1
fi

# Requesting dense without a qualified runtime must keep the vectorless result.
DENSE_JSON="$("$KB_PYTHON" -m knot_base.cli search 'atlas' \
  --vault "$KNOWLEDGE" --dense local --json)"
"$KB_PYTHON" - "$DENSE_JSON" <<'PY'
import json
import sys

payload = json.loads(sys.argv[1])["result"]
assert payload["hits"], payload
assert "SEMANTIC_UNAVAILABLE" in payload["diagnostics"], payload
PY

# Explicit rebuild must keep the same canonical citations.
REBUILD_JSON="$("$KB_PYTHON" -m knot_base.cli index build --vault "$KNOWLEDGE" --rebuild --json)"
if [ "$(printf '%s' "$REBUILD_JSON" | assert_json result rebuilt)" != "true" ]; then
  echo "expected an explicit rebuild" >&2
  exit 1
fi
AFTER_REBUILD="$("$KB_PYTHON" -m knot_base.cli search 'Measurement overview' \
  --vault "$KNOWLEDGE" --limit 3 --json)"
"$KB_PYTHON" - "$SEARCH_JSON" "$AFTER_REBUILD" <<'PY'
import json
import sys

before = json.loads(sys.argv[1])["result"]["hits"]
after = json.loads(sys.argv[2])["result"]["hits"]
assert [hit["citation"] for hit in before] == [hit["citation"] for hit in after]
PY

# FTS5 must be a real local capability, not a declared one.
"$KB_PYTHON" - <<'PY'
import sqlite3

connection = sqlite3.connect(":memory:")
try:
    connection.execute("CREATE VIRTUAL TABLE probe USING fts5(body)")
    connection.execute("INSERT INTO probe(body) VALUES ('ok')")
    assert connection.execute("SELECT body FROM probe WHERE probe MATCH 'ok'").fetchone() == ("ok",)
finally:
    connection.close()
PY

if [ "$(snapshot "$KNOWLEDGE")" != "$BEFORE_KNOWLEDGE" ]; then
  echo "knowledge fixture bytes changed" >&2
  exit 1
fi
if [ "$(snapshot "$RICH")" != "$BEFORE_RICH" ]; then
  echo "rich fixture bytes changed" >&2
  exit 1
fi

echo "v1-04 offline demonstration: OK"
