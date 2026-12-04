#!/usr/bin/env bash
# Bootstrap a fully offline, license-gated development environment.
#
# Usage:
#   tools/bootstrap-offline.sh <platform> <wheelhouse> <venv> [--sbom FILE]
#
# The target venv must be absent or empty. Nothing is installed until the
# artifacts gate has verified the private staged wheel copies.
set -euo pipefail

usage() {
  echo "usage: $0 <platform> <wheelhouse> <venv> [--sbom FILE]" >&2
  exit 2
}

[ "$#" -ge 3 ] || usage
platform=$1
wheelhouse=$2
venv=$3
shift 3

sbom=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --sbom)
      [ "$#" -ge 2 ] || usage
      sbom=$2
      shift 2
      ;;
    *)
      usage
      ;;
  esac
done

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python=${KB_PYTHON:-python3}

if ! command -v "$python" >/dev/null 2>&1; then
  echo "ERROR [BOOTSTRAP] qualified Python interpreter is unavailable" >&2
  exit 2
fi

if [ -e "$venv" ]; then
  if [ ! -d "$venv" ] || [ -n "$(ls -A "$venv" 2>/dev/null || true)" ]; then
    echo "ERROR [BOOTSTRAP] target venv must be absent or empty" >&2
    exit 2
  fi
fi

if [ ! -d "$wheelhouse" ]; then
  echo "ERROR [BOOTSTRAP] wheelhouse directory is unavailable" >&2
  exit 2
fi

stage=$(mktemp -d "${TMPDIR:-/tmp}/knot-base-wheelhouse.XXXXXX")
cleanup() {
  rm -rf "$stage"
}
trap cleanup EXIT

# Copy and verify the selected bytes in private scratch before any install.
cp "$wheelhouse"/*.whl "$stage"/
"$python" "$root/tools/check_dependencies.py" \
  --phase artifacts \
  --platform "$platform" \
  --wheelhouse "$stage"

# Refuse to reuse a partial environment.
if [ -e "$venv" ] && [ -n "$(ls -A "$venv" 2>/dev/null || true)" ]; then
  echo "ERROR [BOOTSTRAP] target venv changed during bootstrap" >&2
  exit 2
fi

"$python" -m venv "$venv"

PIP_CONFIG_FILE=/dev/null \
PYTHONNOUSERSITE=1 \
PIP_NO_INDEX=1 \
PIP_DISABLE_PIP_VERSION_CHECK=1 \
"$venv/bin/python" -m pip install \
  --no-index \
  --find-links "$stage" \
  --require-hashes \
  --only-binary=:all: \
  --no-deps \
  --no-warn-script-location \
  -r "$root/requirements/locks/$platform.txt"

"$venv/bin/python" -m pip check

install_args=(--phase installed --platform "$platform" --root "$root")
if [ -n "$sbom" ]; then
  install_args+=(--sbom "$sbom")
fi
"$venv/bin/python" "$root/tools/check_dependencies.py" "${install_args[@]}"

echo "OK [bootstrap] offline environment verified for $platform"
