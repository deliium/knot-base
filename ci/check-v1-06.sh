#!/usr/bin/env bash
# Offline v1-06 review/apply/recovery demonstration. No network, no real vault.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="${KB_PYTHON:-$ROOT/.venv/bin/python}"
KB="${KB_BIN:-$ROOT/.venv/bin/kb}"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/kb-v1-06.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

export HOME="$WORK/home"
export XDG_CONFIG_HOME="$WORK/xdg-config"
export XDG_CACHE_HOME="$WORK/xdg-cache"
export XDG_DATA_HOME="$WORK/xdg-data"
export XDG_STATE_HOME="$WORK/xdg-state"
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$XDG_DATA_HOME" "$XDG_STATE_HOME"

VAULT="$WORK/vault"
cp -R "$ROOT/tests/fixtures/compiler-vault" "$VAULT"
git -C "$VAULT" init -q -b main
git -C "$VAULT" add -A
git -C "$VAULT" -c user.name=Fixture -c user.email=fixture@example.invalid commit -qm fixture

ATLAS="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"

"$KB" index build --vault "$VAULT" --json >"$WORK/index.json"
"$KB" compile stage --vault "$VAULT" --note "$ATLAS" --identity continue --json >"$WORK/compile.json"
read -r PROPOSAL VERSION < <(
  "$PY" - "$WORK/compile.json" <<'PY'
import json, sys
result = json.load(open(sys.argv[1]))["result"]
print(result["proposal_id"], result["version"])
PY
)
"$KB" proposals stage --origin compiler --proposal "$PROPOSAL" --version "$VERSION" --vault "$VAULT" --json \
  >"$WORK/review.json"
read -r REVIEW REVISION DIGEST < <(
  "$PY" - "$WORK/review.json" <<'PY'
import json, sys
result = json.load(open(sys.argv[1]))["result"]
print(result["proposal_id"], result["version"], result["digest"])
PY
)
"$KB" proposals show --proposal "$REVIEW" --version "$REVISION" --section structure --vault "$VAULT" --json \
  >"$WORK/show.json"
"$KB" proposals diff --proposal "$REVIEW" --version "$REVISION" --vault "$VAULT" --json >"$WORK/diff.json"
"$PY" - "$WORK/diff.json" <<'PY'
import json, sys
text = json.load(open(sys.argv[1]))["result"]["diff"]
assert "atlas.md" in text or "comparison-tables" in text, text[:300]
PY

"$PY" "$ROOT/tools/pty_review.py" -- "$KB" proposals approve --proposal "$REVIEW" --version "$REVISION" \
  --digest "$DIGEST" --vault "$VAULT" >"$WORK/approve.out"
cp "$VAULT/assets/diagram.png" "$WORK/diagram.bin"
git -C "$VAULT" update-index --assume-unchanged assets/diagram.png
printf 'drift' >>"$VAULT/assets/diagram.png"
set +e
"$PY" "$ROOT/tools/pty_review.py" -- "$KB" proposals apply --proposal "$REVIEW" --version "$REVISION" \
  --digest "$DIGEST" --vault "$VAULT" --json >"$WORK/apply-drift.out" 2>&1
DRIFT=$?
set -e
if [ "$DRIFT" -eq 0 ] || ! grep -q 'STALE_REVISION' "$WORK/apply-drift.out"; then
  echo "v1-06 offline demonstration: FAILED (attachment drift was not refused)" >&2
  cat "$WORK/apply-drift.out" >&2
  exit 1
fi
git -C "$VAULT" update-index --no-assume-unchanged assets/diagram.png
cp "$WORK/diagram.bin" "$VAULT/assets/diagram.png"
"$PY" "$ROOT/tools/pty_review.py" -- "$KB" proposals apply --proposal "$REVIEW" --version "$REVISION" \
  --digest "$DIGEST" --vault "$VAULT" --json >"$WORK/apply.out"
read -r TRANSACTION < <(
  "$PY" - "$WORK/apply.out" <<'PY'
import json, re, sys
text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
match = re.search(r'"transaction_id":"([0-9a-f]+)"', text)
if not match:
    match = re.search(r"transaction: ([0-9a-f]+)", text)
assert match, text[-500:]
print(match.group(1))
PY
)

"$PY" - "$VAULT" <<'PY'
import sys
from pathlib import Path
vault = Path(sys.argv[1])
notes = [path for path in vault.rglob("*.md") if ".git" not in path.parts]
text = "\n".join(path.read_text(encoding="utf-8") for path in notes)
assert "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa" in text
assert "|" in text and "```" in text and "\\alpha" in text
assert (vault / "assets" / "diagram.png").exists()
originals = [path for path in (vault / ".knowledge" / "originals").rglob("*") if path.is_file()]
assert originals, "retained originals are missing"
PY

"$PY" "$ROOT/tools/pty_review.py" -- "$KB" recover --transaction "$TRANSACTION" --finalize --vault "$VAULT" \
  >"$WORK/finalize.out"

# A second apply must not re-mint authority.
set +e
"$KB" proposals apply --proposal "$REVIEW" --version "$REVISION" --digest "$DIGEST" --vault "$VAULT" --json \
  >"$WORK/reapply.json" 2>/dev/null
REAPPLY=$?
set -e
if [ "$REAPPLY" -eq 0 ]; then
  echo "v1-06 offline demonstration: FAILED (replay was accepted)" >&2
  exit 1
fi

"$PY" -m pytest -q -p no:cacheprovider --basetemp="$WORK/pytest" \
  "$ROOT/tests/integration/test_apply_recovery.py" "$ROOT/tests/unit/test_apply_git.py" \
  >"$WORK/recovery-tests.out"
grep -q "passed" "$WORK/recovery-tests.out"

echo "v1-06 offline demonstration: OK"
