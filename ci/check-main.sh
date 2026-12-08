#!/usr/bin/env bash
# Template launcher for a systemd timer. Install a reviewed copy outside the
# checkout; ExecStart must reference that copy, never a script from the live tree.
#
# Required environment:
#   KB_CHECKOUT     absolute path to the local checkout (must be on main)
#   KB_PLATFORM     qualified platform key
#   KB_WHEELHOUSE   absolute path to the operator-provisioned wheelhouse
#   KB_STATE        absolute operator state directory (outside Git)
set -euo pipefail

: "${KB_CHECKOUT:?KB_CHECKOUT is required}"
: "${KB_PLATFORM:?KB_PLATFORM is required}"
: "${KB_WHEELHOUSE:?KB_WHEELHOUSE is required}"
: "${KB_STATE:?KB_STATE is required}"

if [ "$(git -C "$KB_CHECKOUT" symbolic-ref --short HEAD)" != "main" ]; then
  echo "ERROR [CI] checkout is not on main" >&2
  exit 1
fi

sha=$(git -C "$KB_CHECKOUT" rev-parse refs/heads/main)
mkdir -p "$KB_STATE"
lock="$KB_STATE/lock"
if ! mkdir "$lock" 2>/dev/null; then
  echo "ERROR [CI] another CI run holds $lock" >&2
  exit 1
fi
cleanup() {
  rmdir "$lock" 2>/dev/null || true
  rm -rf "${scratch:-}"
}
trap cleanup EXIT

scratch=$(mktemp -d "$KB_STATE/run.XXXXXX")
export_dir="$scratch/src"
archive="$scratch/source.tar"
mkdir -p "$export_dir"
git -C "$KB_CHECKOUT" archive --format=tar "$sha" > "$archive"
tar -x -f "$archive" -C "$export_dir"
if [ -e "$export_dir/.git" ]; then
  echo "ERROR [CI] exported source contains a .git directory" >&2
  exit 1
fi

started=$(date -u +%Y-%m-%dT%H:%M:%SZ)
export KB_SOURCE_SHA="$sha"
export KB_ARCHIVE="$archive"
export KB_EVIDENCE_DIR="$KB_STATE/evidence"
mkdir -p "$KB_EVIDENCE_DIR"
set +e
unshare --user --map-root-user --net -- bash "$export_dir/ci/check-linux.sh" "$KB_PLATFORM" "$KB_WHEELHOUSE"
status=$?
set -e
finished=$(date -u +%Y-%m-%dT%H:%M:%SZ)
printf '{"sha":"%s","platform":"%s","status":%d,"started":"%s","finished":"%s"}\n' \
  "$sha" "$KB_PLATFORM" "$status" "$started" "$finished" > "$KB_STATE/last-run.json"
exit "$status"
