#!/usr/bin/env bash
# Read-only v1-03 offline demonstration. No pytest, Ruff or mypy here.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KB_PYTHON="${KB_PYTHON:-$ROOT/.venv/bin/python}"
VAULT="$ROOT/tests/fixtures/knowledge-vault"
LEGACY="$ROOT/tests/fixtures/vault"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/kb-v1-03-demo.XXXXXX")"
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

BEFORE="$(snapshot "$VAULT")"
BEFORE_LEGACY="$(snapshot "$LEGACY")"

PATH_JSON="$("$KB_PYTHON" -m knot_base.cli knowledge path \
  20000000-0000-4000-8000-000000000001 \
  20000000-0000-4000-8000-000000000003 \
  --vault "$VAULT" --json)"
STATE="$(printf '%s' "$PATH_JSON" | assert_json result state)"
STEP_ONE="$(printf '%s' "$PATH_JSON" | assert_json result steps 0 relation_id)"
STEP_TWO="$(printf '%s' "$PATH_JSON" | assert_json result steps 1 relation_id)"
if [ "$STATE" != '"found"' ]; then
  echo "expected a found path, got $STATE" >&2
  exit 1
fi
if [ "$STEP_ONE" != '"40000000-0000-4000-8000-000000000001"' ]; then
  echo "unexpected first step: $STEP_ONE" >&2
  exit 1
fi
if [ "$STEP_TWO" != '"40000000-0000-4000-8000-000000000002"' ]; then
  echo "unexpected second step: $STEP_TWO" >&2
  exit 1
fi

REVERSE="$("$KB_PYTHON" -m knot_base.cli knowledge path \
  20000000-0000-4000-8000-000000000003 \
  20000000-0000-4000-8000-000000000001 \
  --vault "$VAULT" --json)"
REVERSE_STATE="$(printf '%s' "$REVERSE" | assert_json result state)"
if [ "$REVERSE_STATE" != '"no_path"' ]; then
  echo "expected no_path in reverse, got $REVERSE_STATE" >&2
  exit 1
fi

CUTOFF="$("$KB_PYTHON" -m knot_base.cli knowledge path \
  20000000-0000-4000-8000-000000000001 \
  20000000-0000-4000-8000-000000000003 \
  --vault "$VAULT" --max-depth 1 --json)"
CUTOFF_STATE="$(printf '%s' "$CUTOFF" | assert_json result state)"
if [ "$CUTOFF_STATE" != '"budget_exhausted"' ]; then
  echo "expected budget_exhausted at depth one, got $CUTOFF_STATE" >&2
  exit 1
fi

PROVENANCE="$("$KB_PYTHON" -m knot_base.cli knowledge provenance \
  30000000-0000-4000-8000-000000000003 --excerpt --vault "$VAULT" --json)"
EXCERPT="$(printf '%s' "$PROVENANCE" | assert_json result excerpt text)"
EXCERPT_ID="$(printf '%s' "$PROVENANCE" | assert_json result evidence_id)"
if [ "$EXCERPT" != '"Specimen"' ]; then
  echo "unexpected source excerpt: $EXCERPT" >&2
  exit 1
fi
if [ "$EXCERPT_ID" != '"30000000-0000-4000-8000-000000000003"' ]; then
  echo "unexpected source evidence id: $EXCERPT_ID" >&2
  exit 1
fi

"$KB_PYTHON" -m knot_base.cli knowledge export --vault "$VAULT" > "$WORK/envelope.json"
IMPORT="$("$KB_PYTHON" -m knot_base.cli knowledge check-import --vault "$VAULT" --json < "$WORK/envelope.json")"
IMPORT_STATE="$(printf '%s' "$IMPORT" | assert_json result state)"
if [ "$IMPORT_STATE" != '"validated"' ]; then
  echo "expected validated import, got $IMPORT_STATE" >&2
  exit 1
fi

LEGACY_LINT="$("$KB_PYTHON" -m knot_base.cli knowledge lint --vault "$LEGACY" --json)"
printf '%s' "$LEGACY_LINT" | "$KB_PYTHON" -c '
import json
import sys

payload = json.load(sys.stdin)
codes = {item["code"] for item in payload["result"]["diagnostics"]}
if "legacy_record_needs_review" not in codes:
    raise SystemExit("legacy_record_needs_review missing from lint output")
'

AFTER="$(snapshot "$VAULT")"
AFTER_LEGACY="$(snapshot "$LEGACY")"
if [ "$BEFORE" != "$AFTER" ]; then
  echo "knowledge-vault fixture bytes changed during the demonstration" >&2
  exit 1
fi
if [ "$BEFORE_LEGACY" != "$AFTER_LEGACY" ]; then
  echo "legacy fixture bytes changed during the demonstration" >&2
  exit 1
fi

echo "v1-03 offline demonstration: OK"
