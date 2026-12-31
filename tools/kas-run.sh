#!/usr/bin/env bash
# Runs the build-input writers, then kas with the given args.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: tools/kas-run.sh [--help] <kas args...>

Runs in the build environment, whose image holds the kas it runs; anywhere else it starts that environment
through tools/build-env.sh and runs there.

Environment, in the build environment:
  SSTATE_DIR, DL_DIR  required, each an existing directory
  BB_HASHSERVE, SSTATE_MIRRORS, SOURCE_MIRROR_URL, PIPELINE_KEYS_DIR  optional
  Each is described in docs/image.md, "The build environment".

Exits with kas's status, a failing writer's status, 1 if the build environment is not the checkout's, SSTATE_DIR
or DL_DIR is unset or not a directory or local/keys cannot be linked, or 2 on bad usage.
USAGE
}

if [[ "${1:-}" = "--help" ]]; then
  usage
  exit 0
fi

if [[ $# -eq 0 ]]; then
  usage >&2
  exit 2
fi

cd "$(dirname "$0")/.."

if [[ -z "${BUILD_ENV_DEFINITION:-}" ]]; then
  exec tools/build-env.sh tools/kas-run.sh "$@"
fi
tools/check-build-env.sh

for var in SSTATE_DIR DL_DIR; do
  if [[ ! -d "${!var:-}" ]]; then
    echo "tools/kas-run.sh: $var is '${!var:-}', not an existing directory" >&2
    exit 1
  fi
done

meta-wisekiosk/classes/write-build-rev.sh
python3 meta-wisekiosk/recipes-wisekiosk/wisekiosk/app-deps.py

if [[ -n "${PIPELINE_KEYS_DIR:-}" ]]; then
  mkdir -p local
  ln -sfnT "$PIPELINE_KEYS_DIR" local/keys
fi

unset VIRTUAL_ENV
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin exec kas "$@"
