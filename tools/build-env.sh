#!/usr/bin/env bash
# Runs a command in the build environment build-env/ describes, in a container.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: tools/build-env.sh [--help] <command...>

Builds the image build-env/ describes, for the calling user, and runs the command in it from the repository root.
Needs Docker. The checkout is mounted at its own path, and so are the caches and the keys directory.

Environment:
  SSTATE_DIR, DL_DIR  optional; unset, each is a directory made under ~/.cache/meta-wisekiosk
  BB_HASHSERVE, SSTATE_MIRRORS, SOURCE_MIRROR_URL, PIPELINE_KEYS_DIR, BENCH_MACHINE, BB_NUMBER_THREADS,
  PARALLEL_MAKE  optional, handed on
  Each is described in docs/image.md, "The build environment".

Exits with the command's status, or docker's if the image does not build or the container does not start.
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

cache=${XDG_CACHE_HOME:-$HOME/.cache}/meta-wisekiosk
mkdir -p "$cache/home"
if [[ -z "${SSTATE_DIR:-}" ]]; then
  SSTATE_DIR=$cache/sstate-cache
  mkdir -p "$SSTATE_DIR"
fi
if [[ -z "${DL_DIR:-}" ]]; then
  DL_DIR=$cache/downloads
  mkdir -p "$DL_DIR"
fi

image=meta-wisekiosk-build-env
uid=$(id -u)
gid=$(id -g)
iidfile=$(mktemp)
docker build --target build-env --tag "$image" --iidfile "$iidfile" \
  --build-arg "BUILDER_UID=$uid" --build-arg "BUILDER_GID=$gid" "$PWD/build-env" >&2
image_id=$(<"$iidfile")
rm -f "$iidfile"

options=(--rm --init "--workdir=$PWD")
if [[ -t 0 && -t 1 ]]; then
  options+=(--interactive --tty)
fi
# --mount, not --volume: a directory that does not exist is an error, not made as root.
options+=(
  --mount "type=bind,src=$PWD,dst=$PWD"
  --mount "type=bind,src=$cache/home,dst=/builder"
  --mount "type=bind,src=$SSTATE_DIR,dst=$SSTATE_DIR" --env "SSTATE_DIR=$SSTATE_DIR"
  --mount "type=bind,src=$DL_DIR,dst=$DL_DIR" --env "DL_DIR=$DL_DIR"
  --env SSTATE_MIRRORS --env SOURCE_MIRROR_URL --env BB_HASHSERVE --env BENCH_MACHINE
  --env BB_NUMBER_THREADS --env PARALLEL_MAKE
)
# In a linked worktree the clone's git directory is outside the checkout, and the checkout's .git file points into it.
common=$(git rev-parse --path-format=absolute --git-common-dir)
if [[ "$common" != "$PWD"/* ]]; then
  options+=(--mount "type=bind,src=$common,dst=$common,readonly")
fi
if [[ -n "${PIPELINE_KEYS_DIR:-}" ]]; then
  options+=(--mount "type=bind,src=$PIPELINE_KEYS_DIR,dst=$PIPELINE_KEYS_DIR,readonly" --env PIPELINE_KEYS_DIR)
fi
exec docker run "${options[@]}" "$image_id" "$@"
