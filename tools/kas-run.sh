#!/usr/bin/env bash
# Runs the build-input writers, then kas with the given args.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: tools/kas-run.sh [--help] <kas args...>

Runs the kas the repository pins, `.venv/bin/kas`, which `uv sync` installs from uv.lock; nothing here
starts a container.

Environment:
  SSTATE_DIR, DL_DIR  required, each an existing directory
  BB_HASHSERVE, SSTATE_MIRRORS, PIPELINE_KEYS_DIR  optional
  Each is described in docs/image.md, "Setting up a build host".

Exits with kas's status, a failing writer's status, 1 if SSTATE_DIR or DL_DIR is unset or not a
directory, if .venv/bin/kas is missing (run `uv sync`) or local/keys cannot be linked, or 2 on bad usage.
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

for var in SSTATE_DIR DL_DIR; do
  if [[ ! -d "${!var:-}" ]]; then
    echo "tools/kas-run.sh: $var is '${!var:-}', not an existing directory" >&2
    exit 1
  fi
done

cd "$(dirname "$0")/.."

if [[ ! -x "$PWD/.venv/bin/kas" ]]; then
  echo "tools/kas-run.sh: $PWD/.venv/bin/kas is missing; run 'uv sync --locked' first" >&2
  exit 1
fi

meta-wisekiosk/classes/write-build-rev.sh
python3 meta-wisekiosk/recipes-wisekiosk/wisekiosk/app-deps.py

if [[ -n "${PIPELINE_KEYS_DIR:-}" ]]; then
  mkdir -p local
  ln -sfnT "$PIPELINE_KEYS_DIR" local/keys
fi

unset VIRTUAL_ENV
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin exec "$PWD/.venv/bin/kas" "$@"
