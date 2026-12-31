#!/usr/bin/env bash
# Runs a command in the container build-env/Dockerfile describes.
set -euo pipefail

if [[ $# -eq 0 || "$1" = "--help" ]]; then
  cat <<'USAGE'
Usage: tools/build-env.sh <command...>

Builds the container's image for the calling user and runs the command in it, with the repository's mise tools, from
the repository root, mounted at its own path. Needs Docker. docs/image.md, "Setting up a build host", describes the
environment it hands on; SSTATE_DIR and DL_DIR, where unset, are directories made under ~/.cache/meta-wisekiosk.
USAGE
  [[ $# -gt 0 ]]
  exit
fi

cd "$(dirname "$0")/.."

cache=${XDG_CACHE_HOME:-$HOME/.cache}/meta-wisekiosk
mkdir -p "$cache"/{home,sstate-cache,downloads}
export SSTATE_DIR=${SSTATE_DIR:-$cache/sstate-cache} DL_DIR=${DL_DIR:-$cache/downloads}
export MISE_TRUSTED_CONFIG_PATHS=$PWD

image=meta-wisekiosk-build-env
uid=$(id -u)
gid=$(id -g)
docker build --tag "$image" --build-arg "BUILDER_UID=$uid" --build-arg "BUILDER_GID=$gid" build-env >&2

# --mount, not --volume: a directory that does not exist is an error, not made as root.
options=(
  --rm --init --workdir "$PWD"
  --mount "type=bind,src=$PWD,dst=$PWD"
  --mount "type=bind,src=$cache/home,dst=/builder"
  --mount "type=bind,src=$SSTATE_DIR,dst=$SSTATE_DIR" --env SSTATE_DIR
  --mount "type=bind,src=$DL_DIR,dst=$DL_DIR" --env DL_DIR
  --env SSTATE_MIRRORS --env SOURCE_MIRROR_URL --env BB_HASHSERVE --env BENCH_MACHINE
  --env BB_NUMBER_THREADS --env PARALLEL_MAKE
  --env MISE_TRUSTED_CONFIG_PATHS
)
if [[ -t 0 && -t 1 ]]; then
  options+=(--interactive --tty)
fi
if [[ -n "${PIPELINE_KEYS_DIR:-}" ]]; then
  options+=(--mount "type=bind,src=$PIPELINE_KEYS_DIR,dst=$PIPELINE_KEYS_DIR,readonly" --env PIPELINE_KEYS_DIR)
fi
# A linked worktree's git directory is outside it.
common=$(git rev-parse --path-format=absolute --git-common-dir)
if [[ "$common" != "$PWD"/* ]]; then
  options+=(--mount "type=bind,src=$common,dst=$common,readonly")
fi
exec docker run "${options[@]}" "$image" mise exec -- "$@"
