#!/usr/bin/env bash
# Runs the build-input writers, then kas with the given args.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: tools/kas-run.sh [--help] <kas args...>

Runs the kas on the system PATH, inside the build container: the build agent's image is the kas
image, so nothing here starts a container.

Environment:
  SSTATE_DIR, DL_DIR  required, each an existing directory; docs/image.md, "Setting up a build
                      host", says what they hold
  BB_HASHSERVE, SSTATE_MIRRORS  optional: the site's hash-equivalence server and sstate mirror
  PIPELINE_KEYS_DIR   the signing keys, linked at local/keys; refused where local/keys is a directory

Exits with kas's status, a failing writer's status, 1 if SSTATE_DIR or DL_DIR is unset or not a
directory or local/keys cannot be linked, or 2 on bad usage.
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

meta-wisekiosk/classes/write-build-rev.sh
python3 meta-wisekiosk/recipes-wisekiosk/wisekiosk/app-deps.py

if [[ -n "${PIPELINE_KEYS_DIR:-}" ]]; then
  mkdir -p local
  ln -sfnT "$PIPELINE_KEYS_DIR" local/keys
fi

# bitbake runs on the image's own Python, never the project's .venv or mise's.
unset VIRTUAL_ENV
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin exec kas "$@"
