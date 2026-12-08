#!/usr/bin/env bash
# Offline v1-07 evaluation demonstration: run, report, compare and fidelity findings.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KB_PYTHON="${KB_PYTHON:-$ROOT/.venv/bin/python}"
KB_BIN="${KB_BIN:-$ROOT/.venv/bin/kb}"
BUNDLE="$ROOT/tests/fixtures/evaluation/v1"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/kb-v1-07.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

export HOME="$WORK/home"
export XDG_CONFIG_HOME="$WORK/config"
export XDG_CACHE_HOME="$WORK/cache"
export XDG_DATA_HOME="$WORK/data"
export XDG_STATE_HOME="$WORK/state"
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$XDG_DATA_HOME" "$XDG_STATE_HOME"

snapshot() {
  find "$BUNDLE" -type f -print0 | sort -z | xargs -0 sha256sum
}

BEFORE="$(snapshot)"

FIRST_JSON="$("$KB_BIN" eval run --bundle "$BUNDLE" --subset smoke --suite baseline --json)"
FIRST="$("$KB_PYTHON" -c 'import json,sys; print(json.load(sys.stdin)["result"]["run_id"])' <<<"$FIRST_JSON")"
SECOND_JSON="$("$KB_BIN" eval run --bundle "$BUNDLE" --subset smoke --suite baseline --json)"
SECOND="$("$KB_PYTHON" -c 'import json,sys; print(json.load(sys.stdin)["result"]["run_id"])' <<<"$SECOND_JSON")"
if [ "$FIRST" = "$SECOND" ]; then
  echo "repeat runs must use distinct opaque IDs" >&2
  exit 1
fi

"$KB_BIN" eval report "$FIRST" --format markdown >"$WORK/report.md"
grep -q "native-lexical" "$WORK/report.md"
grep -q "NOT TESTED" "$WORK/report.md"
"$KB_BIN" eval report "$FIRST" --format json >"$WORK/report.json"
"$KB_BIN" eval compare "$FIRST" "$SECOND" --format json >"$WORK/compare.json"

"$KB_PYTHON" - "$WORK/compare.json" "$WORK/report.json" <<'PY'
import json
import sys

comparison = json.load(open(sys.argv[1], encoding="utf-8"))["result"]
assert comparison["comparable"] is True, comparison
assert comparison["comparable_cost"] is True, comparison
for arm, values in comparison["deltas"].items():
    if "recall_5" in values:
        assert values["recall_5"] == 0.0, (arm, values)
        assert values["span_coverage"] == 0.0, (arm, values)
receipt = json.load(open(sys.argv[2], encoding="utf-8"))["result"]
statuses = {arm["arm_id"]: arm["status"] for arm in receipt["arms"]}
for arm in ("A", "B", "C", "D", "E", "F"):
    assert statuses[arm] == "NOT TESTED", statuses
assert statuses["native-lexical"] == "EVALUATED"
assert statuses["native-lexical-graph"] == "EVALUATED"
assert statuses["compiler-fidelity"] == "EVALUATED"
assert statuses["review-safety"] == "EVALUATED"
assert "traces" in receipt["checksums"]
assert "judgments" in receipt["checksums"]
assert receipt["network"] == "offline"
assert receipt["public_sha256"] == "8b1dcd9474e765ed793dee10306b2ed62cd74eb7c039f50db9f5c60de7ed5df9"
PY

COMPILER_JSON="$("$KB_BIN" eval run --bundle "$BUNDLE" --subset smoke --suite compiler --json)"
COMPILER="$("$KB_PYTHON" -c 'import json,sys; print(json.load(sys.stdin)["result"]["run_id"])' <<<"$COMPILER_JSON")"
"$KB_BIN" eval report "$COMPILER" --format json >"$WORK/compiler.json"

"$KB_PYTHON" - "$WORK/compiler.json" <<'PY'
import json
import sys

receipt = json.load(open(sys.argv[1], encoding="utf-8"))["result"]
statuses = {arm["arm_id"]: arm["status"] for arm in receipt["arms"]}
assert statuses["compiler-fidelity"] == "EVALUATED", statuses
assert statuses["review-safety"] == "EVALUATED", statuses
assert "native-lexical" not in statuses, statuses
PY

if "$KB_BIN" eval run --bundle "$BUNDLE" --subset smoke --suite baseline --profile unavailable --json >/dev/null 2>&1; then
  echo "an unqualified evaluation profile must be refused" >&2
  exit 1
fi

"$KB_PYTHON" - <<'PY'
from knot_base.application.eval_compiler import score_compiler
from knot_base.domain.evaluation import (
    CompilerJudgmentV1,
    CompilerObservationV1,
    ObservedElement,
    ProtectedLiteral,
    RequiredSlice,
)
from knot_base.domain.results import Ok

note = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
judgment = CompilerJudgmentV1(
    case_id="scratch",
    note_id=note,
    source_sha256="0" * 64,
    expected_actions=("ENRICH",),
    required_slices=(
        RequiredSlice("table", note, "1" * 64, 0, 10),
        RequiredSlice("image", note, "2" * 64, 10, 20),
    ),
    protected_literals=(ProtectedLiteral("1,024.75"),),
)
corrupt = CompilerObservationV1(
    case_id="scratch",
    snapshot_digest="3" * 64,
    actions=("ENRICH",),
    elements=(ObservedElement("table", note, "4" * 64, "active"),),
    text_by_note=((note, b"1,024.75"),),
)
missing = CompilerObservationV1(
    case_id="scratch",
    snapshot_digest="3" * 64,
    actions=("ENRICH",),
    elements=(ObservedElement("table", note, "1" * 64, "active"),),
    text_by_note=((note, b"1,024.75"),),
)
corrupt_report = score_compiler(judgment, corrupt)
missing_report = score_compiler(judgment, missing)
assert isinstance(corrupt_report, Ok) and corrupt_report.value.corrupt == 1
assert isinstance(missing_report, Ok) and missing_report.value.missing == 1
PY

AFTER="$(snapshot)"
if [ "$BEFORE" != "$AFTER" ]; then
  echo "admitted fixture bytes changed during the evaluation" >&2
  exit 1
fi

echo "v1-07 offline demonstration: OK"
