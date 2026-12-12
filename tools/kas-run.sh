#!/usr/bin/env bash
# Runs the build-input writers, then kas-container with the given args.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: tools/kas-run.sh [--help] <kas-container args...>

Runs kas-container as `uv run --locked kas-container`, from this checkout's locked dev environment.

Mounts $HOME/.local/share/bitbake-hashserv read-only at /hashserv; refuses to
run if that directory is missing.

Takes no lock: run it under `bench exec build --`, which holds the build place for
as long as kas-container runs.

Environment:
  SSTATE_DIR, DL_DIR  required, each an existing directory; docs/image.md, "The shared sstate
                      cache and downloads", says where they come from
  PIPELINE_KEYS_DIR   mounted read-only at /work/local/keys; no whitespace. This script
                      makes the checkout's local/keys first, as the calling user, so Docker
                      does not make it root's
  KAS_RUN_TMP_DIR     mounted read-write at the same path inside the container; no
                      whitespace
  KAS_RUN_ENV         space-separated variable NAMES passed through to
                      kas-container as -e NAME, for each that is non-empty

Refuses --runtime-args and --docker-args in <kas-container args...>.

Exits with kas-container's status, a failing writer's status, 1 if SSTATE_DIR or DL_DIR is
unset or not a directory, the bitbake-hashserv data directory is missing or local/keys cannot
be made, or 2 on bad usage.
EOF
}

if [ "${1:-}" = "--help" ]; then
    usage
    exit 0
fi

if [ $# -eq 0 ]; then
    usage >&2
    exit 2
fi

for arg in "$@"; do
    if [ "$arg" = "--runtime-args" ] || [ "$arg" = "--docker-args" ]; then
        echo "tools/kas-run.sh: $arg not allowed; set PIPELINE_KEYS_DIR, KAS_RUN_TMP_DIR or KAS_RUN_ENV instead" >&2
        exit 2
    fi
done

if [[ "${PIPELINE_KEYS_DIR:-}" == *[[:space:]]* ]]; then
    echo "tools/kas-run.sh: PIPELINE_KEYS_DIR must not contain whitespace" >&2
    exit 2
fi

if [[ "${KAS_RUN_TMP_DIR:-}" == *[[:space:]]* ]]; then
    echo "tools/kas-run.sh: KAS_RUN_TMP_DIR must not contain whitespace" >&2
    exit 2
fi

for var in SSTATE_DIR DL_DIR; do
    if [ ! -d "${!var:-}" ]; then
        echo "tools/kas-run.sh: $var is '${!var:-}', not an existing directory: run under \`bench exec build --\`, which sets it from bench.env" >&2
        exit 1
    fi
done

cd "$(dirname "$0")/.."

HASHSERV_DIR="$HOME/.local/share/bitbake-hashserv"
if [ ! -d "$HASHSERV_DIR" ]; then
    echo 'tools/kas-run.sh: bitbake-hashserv data directory missing: see docs/image.md §"Setting up a build host"' >&2
    exit 1
fi

meta-wisekiosk/classes/write-build-rev.sh
python3 meta-wisekiosk/recipes-wisekiosk/wisekiosk/app-deps.py

runtime="-v $HASHSERV_DIR:/hashserv:ro"
if [ -n "${PIPELINE_KEYS_DIR:-}" ]; then
    mkdir -p local/keys || { echo "tools/kas-run.sh: cannot make $PWD/local/keys" >&2; exit 1; }
    runtime="$runtime -v $PIPELINE_KEYS_DIR:/work/local/keys:ro"
fi
if [ -n "${KAS_RUN_TMP_DIR:-}" ]; then
    runtime="$runtime -v $KAS_RUN_TMP_DIR:$KAS_RUN_TMP_DIR"
fi
if [ -n "${KAS_RUN_ENV:-}" ]; then
    for name in $KAS_RUN_ENV; do
        if [ -n "${!name:-}" ]; then
            runtime="$runtime -e $name"
        fi
    done
fi

exec uv run --locked kas-container ${runtime:+--runtime-args "$runtime"} "$@"
