#!/usr/bin/env bash
# Runs the build-input writers, then kas-container with the given args.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: tools/kas-run.sh [--help] <kas-container args...>

Mounts $HOME/.local/share/bitbake-hashserv read-only at /hashserv; refuses to
run if that directory is missing.

Reserves the labgrid place `build` on the host's coordinator (LG_COORDINATOR, else
labgrid's default address; the caller's LG_ENV is not passed on) with priority $BENCH_PRIORITY (0 when unset; higher runs
first), waits for it and holds it for as long as kas-container runs, so one kas build
at a time runs on this host. The place is released and the reservation cancelled
however the build ends: a signal to this script first stops the container it named
kas-run-<pid> through $KAS_CONTAINER_ENGINE (docker), and a signal before the container
exists stops nothing. SIGKILL cannot be handled and leaves the place held until
`labgrid-client -p build release` and `labgrid-client cancel-reservation <token>`.
Only an interactive shell (`shell` with at most one more argument, as `just shell`
makes it) does not take it; a shell given more arguments holds it for as long as it is
open. With BENCH_HOLDS_BUILD=1 the caller already holds the place, and no
reservation is made.

Environment:
  KAS_CONTAINER_ENGINE  the container engine that stops the container; docker when unset
  BENCH_HOLDS_BUILD   1 when the caller holds the build place; this script then
                      reserves and acquires nothing
  BENCH_PRIORITY      the reservation's priority, a number; 0 when unset
  PIPELINE_KEYS_DIR   mounted read-only at /work/local/keys; no whitespace. This script
                      makes the checkout's local/keys first, as the calling user, so Docker
                      does not make it root's
  KAS_RUN_TMP_DIR     mounted read-write at the same path inside the container; no
                      whitespace
  KAS_RUN_ENV         space-separated variable NAMES passed through to
                      kas-container as -e NAME, for each that is non-empty

Refuses --runtime-args and --docker-args in <kas-container args...>.

Exits with kas-container's status, a failing writer's status, 1 if the
bitbake-hashserv data directory is missing, the build place cannot be reserved or
local/keys cannot be made, or 2 on bad usage.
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

cd "$(dirname "$0")/.."

HASHSERV_DIR="$HOME/.local/share/bitbake-hashserv"
if [ ! -d "$HASHSERV_DIR" ]; then
    echo 'tools/kas-run.sh: bitbake-hashserv data directory missing: see docs/image.md §"Setting up a build host"' >&2
    exit 1
fi

token=""
if [ "${BENCH_HOLDS_BUILD:-}" != 1 ] && { [ "${1:-}" != shell ] || [ "$#" -gt 2 ]; }; then
    lg() { env -u LG_ENV uv run --locked --quiet labgrid-client "$@"; }
    held=""
    child=""
    cleanup() {
        "${KAS_CONTAINER_ENGINE:-docker}" stop "kas-run-$$" > /dev/null 2>&1 || true
        if [ -n "$child" ]; then
            kill "$child" 2>/dev/null || true
            wait "$child" 2>/dev/null || true
        fi
        if [ -n "$held" ]; then
            lg -p build release || echo "tools/kas-run.sh: cannot release the build place" >&2
        fi
        if [ -n "$token" ]; then
            lg cancel-reservation "$token" || echo "tools/kas-run.sh: cannot cancel reservation $token" >&2
        fi
    }
    trap cleanup EXIT
    out=$(lg reserve --shell --prio "${BENCH_PRIORITY:-0}" name=build) \
        || { echo "tools/kas-run.sh: cannot reserve the build place: is uv on PATH and the labgrid coordinator reachable?" >&2; exit 1; }
    token=${out#export LG_TOKEN=}
    echo "kas-run: taking the build place (priority ${BENCH_PRIORITY:-0})" >&2
    lg wait "$token" > /dev/null &
    child=$!
    wait "$child"
    child=""
    held=1
    lg -p build acquire >&2
fi

py="${py:-python3}"
tools/write-build-rev.sh
"$py" tools/go-mods.py
"$py" tools/app-lockfile.py

runtime="-v $HASHSERV_DIR:/hashserv:ro"
if [ -n "${PIPELINE_KEYS_DIR:-}" ]; then
    mkdir -p local/keys || { echo "tools/kas-run.sh: cannot make $PWD/local/keys" >&2; exit 1; }
    runtime="$runtime -v $PIPELINE_KEYS_DIR:/work/local/keys:ro"
fi
if [ -n "$token" ]; then
    runtime="$runtime --name kas-run-$$"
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

cmd=(kas-container ${runtime:+--runtime-args "$runtime"} "$@")
[ -n "$token" ] || exec "${cmd[@]}"
# <&0: a background job of a non-interactive shell otherwise reads /dev/null
"${cmd[@]}" <&0 &
child=$!
status=0
wait "$child" || status=$?
child=""
[ "$status" -eq 0 ] || exit "$status"
