#!/usr/bin/env bash
# Read-only v1-05 offline demonstration: preview, stage, show, resume and archive.
# No pytest, Ruff, mypy, model weights, credentials or network here.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KB_PYTHON="${KB_PYTHON:-$ROOT/.venv/bin/python}"
FIXTURE="$ROOT/tests/fixtures/compiler-vault"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/kb-v1-05-demo.XXXXXX")"
export XDG_CACHE_HOME="$WORK/cache"
export XDG_DATA_HOME="$WORK/data"
export XDG_CONFIG_HOME="$WORK/config"
export XDG_STATE_HOME="$WORK/state"
export HOME="$WORK/home"
export GIT_AUTHOR_NAME="Fixture"
export GIT_AUTHOR_EMAIL="fixture@example.invalid"
export GIT_COMMITTER_NAME="Fixture"
export GIT_COMMITTER_EMAIL="fixture@example.invalid"
mkdir -p "$HOME"
trap 'rm -rf "$WORK"' EXIT

VAULT="$WORK/vault"
cp -R "$FIXTURE" "$VAULT"
git -C "$VAULT" init -q
git -C "$VAULT" add .
git -C "$VAULT" -c user.name=Fixture -c user.email=fixture@example.invalid commit -qm fixture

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

ATLAS="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
BEFORE="$(snapshot "$VAULT")"
BEFORE_GIT="$(git -C "$VAULT" status --porcelain)"

"$KB_PYTHON" -m knot_base.cli index build --vault "$VAULT" --json >/dev/null

PREVIEW_JSON="$("$KB_PYTHON" -m knot_base.cli compile preview \
  --vault "$VAULT" --note "$ATLAS" --json --synthetic)"
if [ "$(printf '%s' "$PREVIEW_JSON" | assert_json result status)" != '"preview"' ]; then
  echo "expected a preview status" >&2
  exit 1
fi
if [ "$(printf '%s' "$PREVIEW_JSON" | assert_json result complete)" != "true" ]; then
  echo "expected a complete frozen input" >&2
  exit 1
fi
if [ "$(printf '%s' "$PREVIEW_JSON" | assert_json result inference)" != "null" ]; then
  echo "offline preview must not prepare or send inference" >&2
  exit 1
fi

STAGE_JSON="$("$KB_PYTHON" -m knot_base.cli compile stage \
  --vault "$VAULT" --note "$ATLAS" --json --synthetic)"
if [ "$(printf '%s' "$STAGE_JSON" | assert_json result status)" != '"draft"' ]; then
  echo "expected a staged draft" >&2
  exit 1
fi
PROPOSAL="$(printf '%s' "$STAGE_JSON" | assert_json result proposal_id | tr -d '"')"
VERSION="$(printf '%s' "$STAGE_JSON" | assert_json result version)"
DIGEST="$(printf '%s' "$STAGE_JSON" | assert_json result digest | tr -d '"')"
NOTE_IDS="$(printf '%s' "$STAGE_JSON" | "$KB_PYTHON" -c '
import json, sys
payload = json.load(sys.stdin)["result"]
notes = [item["note_id"] for item in payload["operations"] if item["note_id"]]
print(" ".join(dict.fromkeys(notes)))
')"
if [ -z "$NOTE_IDS" ]; then
  echo "expected at least one created concept or reference note" >&2
  exit 1
fi

REPEAT_JSON="$("$KB_PYTHON" -m knot_base.cli compile stage \
  --vault "$VAULT" --note "$ATLAS" --json --synthetic)"
if [ "$(printf '%s' "$REPEAT_JSON" | assert_json result version)" != "$VERSION" ]; then
  echo "repeat staging must not allocate a new version" >&2
  exit 1
fi
if [ "$(printf '%s' "$REPEAT_JSON" | assert_json result digest | tr -d '"')" != "$DIGEST" ]; then
  echo "repeat staging must keep the same proposal digest" >&2
  exit 1
fi

REPORT_JSON="$("$KB_PYTHON" -m knot_base.cli compile show \
  --vault "$VAULT" --proposal "$PROPOSAL" --version "$VERSION" --report --json)"
"$KB_PYTHON" - "$REPORT_JSON" <<'PY'
import json
import sys

report = json.loads(sys.argv[1])["result"]["report"]
assert report["status"] in {"verified_bytes", "needs_review"}, report["status"]
assert report["counters"]["unresolved"] == 0, report["counters"]
assert report["counters"]["protected_bytes"] > 0, report["counters"]
assert report["rows"], report
PY

NOTES_FILE="$WORK/created-notes.md"
: >"$NOTES_FILE"
for NOTE_ID in $NOTE_IDS; do
  NOTE_JSON="$("$KB_PYTHON" -m knot_base.cli compile show \
    --vault "$VAULT" --proposal "$PROPOSAL" --version "$VERSION" --note "$NOTE_ID" --json)"
  "$KB_PYTHON" - "$NOTE_JSON" >>"$NOTES_FILE" <<'PY'
import json
import sys

note = json.loads(sys.argv[1])["result"]
assert note["content_hash"], note
sys.stdout.write(note["markdown"])
sys.stdout.write("\n")
PY
done
"$KB_PYTHON" - "$NOTES_FILE" <<'PY'
import sys
from pathlib import Path

combined = Path(sys.argv[1]).read_text(encoding="utf-8")
required = (
    "| Alpha  | 0 ops/s",
    "| Beta   | 1,024.75 ops/s",
    "| small   | 0.00",
    "$r = \\alpha / \\beta$",
    "```mermaid",
    "def ratio(alpha: float, beta: float) -> float:",
    "![[assets/diagram.png|Measurement diagram]]",
)
for marker in required:
    assert marker in combined, (marker, combined[:500])
PY

ARCHIVE_JSON="$("$KB_PYTHON" -m knot_base.cli compile stage \
  --vault "$VAULT" --note "$ATLAS" --identity archive --json --synthetic)"
"$KB_PYTHON" - "$ARCHIVE_JSON" <<'PY'
import json
import sys

result = json.loads(sys.argv[1])["result"]
kinds = {item["kind"] for item in result["operations"]}
assert "archive" in kinds, result["operations"]
assert "create" in kinds, result["operations"]
assert result["coverage"]["counters"]["unresolved"] == 0, result["coverage"]["counters"]
PY
ARCHIVE_PROPOSAL="$(printf '%s' "$ARCHIVE_JSON" | assert_json result proposal_id | tr -d '"')"
ARCHIVE_VERSION="$(printf '%s' "$ARCHIVE_JSON" | assert_json result version)"
FROZEN="$("$KB_PYTHON" -m knot_base.cli compile show \
  --vault "$VAULT" --proposal "$ARCHIVE_PROPOSAL" --version "$ARCHIVE_VERSION" \
  --note "$ATLAS" --json)"
"$KB_PYTHON" - "$FROZEN" "$VAULT/atlas.md" <<'PY'
import json
import sys
from pathlib import Path

note = json.loads(sys.argv[1])["result"]
assert note["role"] == "archive", note
assert note["markdown"].encode("utf-8") == Path(sys.argv[2]).read_bytes()
PY

if [ "$(snapshot "$VAULT")" != "$BEFORE" ]; then
  echo "compiler wrote canonical vault content" >&2
  exit 1
fi
if [ "$(git -C "$VAULT" status --porcelain)" != "$BEFORE_GIT" ]; then
  echo "compiler changed the vault worktree" >&2
  exit 1
fi

echo "v1-05 offline demonstration: OK"
