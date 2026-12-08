#!/usr/bin/env bash
# Offline v1-08 demonstration: authoring, repeat, refresh, sync and cache status.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KB_PYTHON="${KB_PYTHON:-$ROOT/.venv/bin/python}"
KB_BIN="${KB_BIN:-$ROOT/.venv/bin/kb}"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/kb-v1-08.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

export HOME="$WORK/home"
export XDG_CONFIG_HOME="$WORK/config"
export XDG_CACHE_HOME="$WORK/cache"
export XDG_DATA_HOME="$WORK/data"
export XDG_STATE_HOME="$WORK/state"
export LC_ALL=C.UTF-8
export TZ=UTC
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$XDG_DATA_HOME" "$XDG_STATE_HOME"

VAULT="$WORK/vault"
cp -a "$ROOT/tests/fixtures/compiler-vault" "$VAULT"
git -C "$VAULT" -c init.defaultBranch=main init -q
git -C "$VAULT" add -A
git -C "$VAULT" -c user.name=Fixture -c user.email=fixture@example.invalid commit -qm seed
ATLAS="$("$KB_PYTHON" - "$VAULT/atlas.md" <<'PY'
import re, sys
text = open(sys.argv[1], encoding="utf-8").read()
match = re.search(r"^id:\s*([0-9a-f-]{36})$", text, re.M)
assert match, "atlas id"
print(match.group(1))
PY
)"

"$KB_BIN" init --vault "$VAULT" --json >/dev/null
"$KB_BIN" doctor --vault "$VAULT" --json >"$WORK/doctor.json"
"$KB_BIN" vault scan --vault "$VAULT" --json >"$WORK/scan.json"
"$KB_BIN" vault parse --vault "$VAULT" --path atlas.md --require-tree --json >/dev/null
"$KB_BIN" index build --vault "$VAULT" --json >"$WORK/build.json"
"$KB_BIN" search Atlas --level l0 --vault "$VAULT" --json >"$WORK/search-l0.json"
"$KB_BIN" search Atlas --level l1 --graph --context-tokens 1024 --vault "$VAULT" --json >"$WORK/search-l1.json"

DRAFT_JSON="$("$KB_BIN" compile stage --note "$ATLAS" --offline --no-llm --max-cost 0 --vault "$VAULT" --json)"
DRAFT="$("$KB_PYTHON" -c 'import json,sys; print(json.load(sys.stdin)["result"]["proposal_id"])' <<<"$DRAFT_JSON")"
DRAFT_VERSION="$("$KB_PYTHON" -c 'import json,sys; print(json.load(sys.stdin)["result"]["version"])' <<<"$DRAFT_JSON")"
REVIEW_JSON="$("$KB_BIN" proposals stage --origin compiler --proposal "$DRAFT" --version "$DRAFT_VERSION" --vault "$VAULT" --json)"
DIGEST="$("$KB_PYTHON" -c 'import json,sys; print(json.load(sys.stdin)["result"]["digest"])' <<<"$REVIEW_JSON")"

"$KB_PYTHON" "$ROOT/tools/pty_review.py" -- "$KB_BIN" proposals approve --proposal "$DRAFT" --version "$DRAFT_VERSION" --digest "$DIGEST" --vault "$VAULT" --json >/dev/null
APPLY_JSON="$("$KB_PYTHON" "$ROOT/tools/pty_review.py" -- "$KB_BIN" proposals apply --proposal "$DRAFT" --version "$DRAFT_VERSION" --digest "$DIGEST" --vault "$VAULT" --json)"
TXID="$(printf '%s\n' "$APPLY_JSON" | "$KB_PYTHON" -c 'import json,sys
for line in sys.stdin:
    line=line.strip()
    if not line.startswith("{"):
        continue
    try:
        value=json.loads(line)
    except Exception:
        continue
    if value.get("command") == "proposals_apply":
        print(value["result"]["transaction_id"])
        break')"
"$KB_PYTHON" "$ROOT/tools/pty_review.py" -- "$KB_BIN" recover --transaction "$TXID" --finalize --vault "$VAULT" --json >/dev/null
"$KB_BIN" index refresh --vault "$VAULT" --json >"$WORK/refresh.json"
"$KB_BIN" search Atlas --level l1 --vault "$VAULT" --json >"$WORK/search-after.json"

git -C "$VAULT" add -A
git -C "$VAULT" -c user.name=Fixture -c user.email=fixture@example.invalid commit -qm applied
BARE="$WORK/vault.git"
git init -q --bare "$BARE"
git -C "$VAULT" remote add origin "$BARE"
git -C "$VAULT" push -q -u origin main
"$KB_BIN" sync verify --vault "$VAULT" --json >"$WORK/sync.json" || { cat "$WORK/sync.json"; exit 1; }
"$KB_BIN" cache status --vault "$VAULT" --json >"$WORK/cache.json"

CLONE_B="$WORK/clone-b"
HOME_B="$WORK/home-b"
XDG_CONFIG_HOME_B="$WORK/config-b"
XDG_CACHE_HOME_B="$WORK/cache-b"
XDG_DATA_HOME_B="$WORK/data-b"
XDG_STATE_HOME_B="$WORK/state-b"
mkdir -p "$HOME_B" "$XDG_CONFIG_HOME_B" "$XDG_CACHE_HOME_B" "$XDG_DATA_HOME_B" "$XDG_STATE_HOME_B"
git clone -q --no-local --branch main "$BARE" "$CLONE_B"
env HOME="$HOME_B" XDG_CONFIG_HOME="$XDG_CONFIG_HOME_B" XDG_CACHE_HOME="$XDG_CACHE_HOME_B" \
  XDG_DATA_HOME="$XDG_DATA_HOME_B" XDG_STATE_HOME="$XDG_STATE_HOME_B" \
  "$KB_BIN" index build --vault "$CLONE_B" --json >"$WORK/build-b.json"
env HOME="$HOME_B" XDG_CONFIG_HOME="$XDG_CONFIG_HOME_B" XDG_CACHE_HOME="$XDG_CACHE_HOME_B" \
  XDG_DATA_HOME="$XDG_DATA_HOME_B" XDG_STATE_HOME="$XDG_STATE_HOME_B" \
  "$KB_BIN" sync verify --vault "$CLONE_B" --json >"$WORK/sync-b.json"
env HOME="$HOME_B" XDG_CONFIG_HOME="$XDG_CONFIG_HOME_B" XDG_CACHE_HOME="$XDG_CACHE_HOME_B" \
  XDG_DATA_HOME="$XDG_DATA_HOME_B" XDG_STATE_HOME="$XDG_STATE_HOME_B" \
  "$KB_BIN" search Atlas --level l1 --vault "$CLONE_B" --json >"$WORK/search-b.json"
if [ "$(git -C "$CLONE_B" branch --format='%(refname:short)')" != "main" ]; then
  echo "unexpected Git branch in second clone" >&2
  exit 1
fi

BUNDLE="$ROOT/tests/fixtures/evaluation/v1"
"$KB_BIN" eval run --bundle "$BUNDLE" --subset smoke --suite baseline --json >"$WORK/eval.json"
RUN_ID="$("$KB_PYTHON" -c 'import json,sys; print(json.load(sys.stdin)["result"]["run_id"])' <<<"$(cat "$WORK/eval.json")")"
"$KB_BIN" eval report "$RUN_ID" --format json >"$WORK/eval-report.json"

"$KB_PYTHON" - "$WORK" <<'PY'
import json
import sys
from pathlib import Path

work = Path(sys.argv[1])
sync = json.loads((work / "sync.json").read_text())["result"]
assert sync["relation"] == "equal" and sync["clean"] is True, sync
assert sync["index_state"] == "ok", sync
cache = json.loads((work / "cache.json").read_text())["result"]
assert cache["state"] == "disabled", cache
sync_b = json.loads((work / "sync-b.json").read_text())["result"]
assert sync_b["relation"] == "equal" and sync_b["clean"] is True, sync_b
assert json.loads((work / "search-b.json").read_text())["result"]["hits"], "second clone search"
refresh = json.loads((work / "refresh.json").read_text())["result"]
assert refresh["rebuilt"] is False, refresh
assert refresh["scanned"] >= 1, refresh
report = json.loads((work / "eval-report.json").read_text())["result"]
assert report["network"] == "offline"
PY

if find "$VAULT" -name '*.sqlite3' -o -name '*-wal' -o -name '*-journal' | grep -q .; then
  echo "live runtime state leaked into the canonical vault" >&2
  exit 1
fi
echo "v1-08 offline demonstration: OK"
