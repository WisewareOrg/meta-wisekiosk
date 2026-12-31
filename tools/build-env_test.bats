# Unit test for tools/build-env.sh: the image it builds and the container it runs a command in.
#
#   bats tools/build-env_test.bats
#
# Runs the shipped script from a scratch checkout, with a mock `docker` first on PATH that records each call's
# arguments, one to a line, in a file named for its subcommand. HOME is a scratch directory.

setup() {
  local root
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  scratch=$BATS_TEST_TMPDIR
  checkout=$scratch/checkout
  unset SSTATE_DIR DL_DIR SSTATE_MIRRORS SOURCE_MIRROR_URL BB_HASHSERVE PIPELINE_KEYS_DIR BENCH_MACHINE XDG_CACHE_HOME
  export HOME=$scratch/home CALLS=$scratch/calls MOCK_IMAGE_ID=sha256:0123abcd
  mkdir -p "$HOME" "$CALLS" "$scratch/bin" "$checkout/tools" "$checkout/build-env"
  git init -q "$checkout"
  cp "$root/tools/build-env.sh" "$checkout/tools/"
  cat >"$scratch/bin/docker" <<'MOCK'
#!/bin/sh
printf '%s\n' "$@" >"$CALLS/$1"
case $1 in
  build)
    [ "${MOCK_BUILD_STATUS:-0}" -eq 0 ] || exit "$MOCK_BUILD_STATUS"
    while [ $# -gt 0 ]; do
      [ "$1" = --iidfile ] && printf '%s' "$MOCK_IMAGE_ID" >"$2"
      shift
    done
    exit 0
    ;;
  run) exit "${MOCK_RUN_STATUS:-0}" ;;
esac
MOCK
  chmod +x "$scratch/bin/docker"
  export PATH=$scratch/bin:$PATH
  load ../meta-wisekiosk/recipes-core/testing/bash.sh
  use_pinned_bash "$root/mise.toml"
  cd "$scratch"
}

# assert_run_has LINE... -- the `docker run` call has each argument, whole
assert_run_has() {
  local line
  for line; do
    grep -qxF -- "$line" "$CALLS/run" || {
      echo "docker run was not given: $line"
      cat "$CALLS/run"
      return 1
    }
  done
}

@test "the image is the checkout's own definition, for the caller's user" {
  run "$checkout/tools/build-env.sh" true
  [ "$status" -eq 0 ]
  [ "$(grep -x -A1 -- --target "$CALLS/build" | tail -n 1)" = build-env ]
  grep -qx "BUILDER_UID=$(id -u)" "$CALLS/build"
  grep -qx "BUILDER_GID=$(id -g)" "$CALLS/build"
  [ "$(tail -n 1 "$CALLS/build")" = "$checkout/build-env" ]
}

@test "the command runs last, its arguments as given, at the checkout's own path" {
  run "$checkout/tools/build-env.sh" some-command --flag 'two words'
  [ "$status" -eq 0 ]
  [ "$(tail -n 3 "$CALLS/run")" = "$(printf '%s\n' some-command --flag 'two words')" ]
  assert_run_has "type=bind,src=$checkout,dst=$checkout" "--workdir=$checkout"
}

@test "with no terminal on stdin, the container is given neither --tty nor --interactive" {
  run "$checkout/tools/build-env.sh" true </dev/null
  [ "$status" -eq 0 ]
  [ "$(grep -cxE -- '--(tty|interactive)' "$CALLS/run")" -eq 0 ]
}

@test "with no cache named, the caches are made under the user's cache directory" {
  run "$checkout/tools/build-env.sh" true
  [ "$status" -eq 0 ]
  local cache=$HOME/.cache/meta-wisekiosk name
  for name in sstate-cache downloads home; do
    [ -d "$cache/$name" ]
  done
  assert_run_has "SSTATE_DIR=$cache/sstate-cache" "type=bind,src=$cache/sstate-cache,dst=$cache/sstate-cache" \
    "DL_DIR=$cache/downloads" "type=bind,src=$cache/downloads,dst=$cache/downloads"
}

@test "the caches the caller names are the ones used, and none is made" {
  export SSTATE_DIR=$scratch/sstate DL_DIR=$scratch/downloads
  run "$checkout/tools/build-env.sh" true
  [ "$status" -eq 0 ]
  assert_run_has "SSTATE_DIR=$SSTATE_DIR" "type=bind,src=$SSTATE_DIR,dst=$SSTATE_DIR" \
    "DL_DIR=$DL_DIR" "type=bind,src=$DL_DIR,dst=$DL_DIR"
  [ ! -e "$SSTATE_DIR" ]
  [ ! -e "$DL_DIR" ]
  [ ! -e "$HOME/.cache/meta-wisekiosk/sstate-cache" ]
}

@test "the keys directory the caller names is mounted read-only" {
  PIPELINE_KEYS_DIR=/some/keys run "$checkout/tools/build-env.sh" true
  [ "$status" -eq 0 ]
  assert_run_has "type=bind,src=/some/keys,dst=/some/keys,readonly" PIPELINE_KEYS_DIR
}

@test "the site's cache server settings and the machine are handed on" {
  run "$checkout/tools/build-env.sh" true
  [ "$status" -eq 0 ]
  assert_run_has SSTATE_MIRRORS SOURCE_MIRROR_URL BB_HASHSERVE BENCH_MACHINE
}

@test "the job-count overrides are handed on" {
  run "$checkout/tools/build-env.sh" true
  [ "$status" -eq 0 ]
  assert_run_has BB_NUMBER_THREADS PARALLEL_MAKE
}

@test "the container runs the image this build wrote, not a tag another build could have moved" {
  run "$checkout/tools/build-env.sh" some-command
  [ "$status" -eq 0 ]
  [ "$(tail -n 2 "$CALLS/run" | head -n 1)" = "$MOCK_IMAGE_ID" ]
}

# the number of bind mounts of the checkout, home, SSTATE_DIR and DL_DIR, which every call has
@test "in an ordinary clone nothing beyond the checkout and the caches is mounted" {
  run "$checkout/tools/build-env.sh" true
  [ "$status" -eq 0 ]
  [ "$(grep -c '^type=bind' "$CALLS/run")" -eq 4 ]
}

@test "in a linked worktree the clone's own git directory is mounted too, read-only, at its own path" {
  local main=$scratch/main
  git init -q "$main"
  git -C "$main" -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m init
  git -C "$main" worktree add -q "$scratch/linked"
  mkdir -p "$scratch/linked/tools" "$scratch/linked/build-env"
  cp "$checkout/tools/build-env.sh" "$scratch/linked/tools/"
  run "$scratch/linked/tools/build-env.sh" true
  [ "$status" -eq 0 ]
  local common
  common=$(git -C "$scratch/linked" rev-parse --path-format=absolute --git-common-dir)
  grep -qxF "type=bind,src=$common,dst=$common,readonly" "$CALLS/run"
}

@test "the container is given no Docker socket" {
  run "$checkout/tools/build-env.sh" true
  [ "$status" -eq 0 ]
  [ "$(grep -c docker.sock "$CALLS/run")" -eq 0 ]
}

@test "an image that does not build ends the run with its status, and nothing is run" {
  MOCK_BUILD_STATUS=3 run "$checkout/tools/build-env.sh" true
  [ "$status" -eq 3 ]
  [ ! -e "$CALLS/run" ]
}

@test "the command's exit status is the script's" {
  MOCK_RUN_STATUS=7 run "$checkout/tools/build-env.sh" false
  [ "$status" -eq 7 ]
}

@test "no command is refused with status 2 and the usage, and docker never runs" {
  run "$checkout/tools/build-env.sh"
  [ "$status" -eq 2 ]
  [[ $output == "Usage: tools/build-env.sh"* ]]
  [ -z "$(ls -A "$CALLS")" ]
}
