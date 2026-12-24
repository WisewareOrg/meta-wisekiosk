# Unit test for tools/kas-run.sh: the keys directory and the refused container arguments.
#
#   bats tools/kas-run_test.bats
#
# Runs the SHIPPED script (or the one named by KAS_RUN_UNDER_TEST) from scratch checkouts. LG_COORDINATOR
# names a port nothing listens on, and recording mocks for `uv`, `bench` and `labgrid-client` that fail
# are first on PATH, so no case can reach a real coordinator or take a place. The `uv` mock passes exactly
# `uv run --locked kas-container <args>` to a recording kas-container off PATH; a `kas-container` on PATH fails
# and records the call. Mocked besides are the build-input writers. HOME is a scratch directory;
# nothing touches the host's hashserv directory, Docker or a real build.
#
# Cases: a keyed call makes local/keys as the caller before the container starts, with the mount still
# read-only, and a call naming KAS_RUN_TMP_DIR mounts it read-write at the same path; an unkeyed call makes
# nothing; a failed mkdir of local/keys stops before the container and names the path; --runtime-args is
# refused with status 2 and the container never starts; each of SSTATE_DIR and DL_DIR, unset or naming a
# missing directory or a regular file, stops the run before the writers and the container and names the
# variable; the script takes no place, so none of uv, bench or labgrid-client is called by any case, beyond
# `uv run --locked kas-container`, and no case runs a kas-container on PATH. The last is checked after every
# case. Every other case runs with both cache variables naming existing scratch directories.
#
# A case fails when run as root, where the unwritable directory the failed-mkdir case makes does not deny a write.

setup() {
  local root tool
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  shipped=${KAS_RUN_UNDER_TEST:-$root/tools/kas-run.sh}
  scratch=$BATS_TEST_TMPDIR
  unset PIPELINE_KEYS_DIR KAS_RUN_TMP_DIR KAS_RUN_ENV
  export HOME=$scratch/home
  export SSTATE_DIR=$scratch/sstate DL_DIR=$scratch/downloads
  mkdir -p "$HOME/.local/share/bitbake-hashserv" "$scratch/bin" "$SSTATE_DIR" "$DL_DIR"
  log=$scratch/log
  export LOG=$log
  export LG_COORDINATOR=127.0.0.1:1
  export PLACE_CALLS=$scratch/place-calls

  export KAS_RECORDER=$scratch/kas-container
  cat >"$KAS_RECORDER" <<'MOCK'
#!/bin/sh
echo "begin writers_ran_first=$([ -e "$LOG.writers" ] && echo yes || echo no)" >> "$LOG"
echo "local=$([ -d local ] && echo yes || echo no) keys_owner=$(stat -c %u local/keys 2>/dev/null || echo none)" >> "$LOG.local"
echo "$*" >> "$LOG.args"
MOCK
  for tool in bench labgrid-client kas-container; do
    # shellcheck disable=SC2016 # the mock expands its own arguments
    printf '#!/bin/sh\necho "%s $*" >> "$PLACE_CALLS"\nexit 99\n' "$tool" >"$scratch/bin/$tool"
  done
  cat >"$scratch/bin/uv" <<'MOCK'
#!/bin/sh
if [ "$1 $2 $3" = "run --locked kas-container" ]; then
    shift 3
    exec "$KAS_RECORDER" "$@"
fi
echo "uv $*" >> "$PLACE_CALLS"
exit 99
MOCK
  chmod +x "$scratch/bin/"* "$KAS_RECORDER"
  export PATH=$scratch/bin:$PATH
}

teardown() {
  chmod -R u+rwx "$scratch" 2>/dev/null || true
  [ ! -e "$PLACE_CALLS" ] || {
    echo "a place was taken:"
    cat "$PLACE_CALLS"
    return 1
  }
}

# a scratch checkout of the script and its mocked build-input writers
mkcheckout() {
  mkdir -p "$scratch/$1/tools" "$scratch/$1/meta-wisekiosk/classes" "$scratch/$1/meta-wisekiosk/recipes-wisekiosk/wisekiosk"
  cp "$shipped" "$scratch/$1/tools/kas-run.sh"
  # shellcheck disable=SC2016 # the mock expands its own variable
  printf '#!/bin/sh\necho writer >> "$LOG.writers"\n' >"$scratch/$1/meta-wisekiosk/classes/write-build-rev.sh"
  : >"$scratch/$1/meta-wisekiosk/recipes-wisekiosk/wisekiosk/app-deps.py"
  chmod +x "$scratch/$1/tools/"*.sh "$scratch/$1/meta-wisekiosk/classes/"*.sh
}

# in_checkout NAME COMMAND... -- runs the command from inside the named scratch checkout
in_checkout() {
  local dir=$1
  shift
  (cd "$scratch/$dir" && "$@")
}

# refuses_cache VAR HOW -- the run with the cache variable unset, missing or a regular file stops before the
# writers and the container and names the variable
refuses_cache() {
  local var=$1 how=$2
  mkcheckout cache
  : >"$scratch/a-file"
  case $how in
    unset) run in_checkout cache env -u "$var" tools/kas-run.sh build c.yaml ;;
    file) run in_checkout cache env "$var=$scratch/a-file" tools/kas-run.sh build c.yaml ;;
    missing) run in_checkout cache env "$var=$scratch/no-such-dir" tools/kas-run.sh build c.yaml ;;
  esac
  [ "$status" -eq 1 ]
  [ ! -e "$log.local" ]
  [ ! -e "$log.writers" ]
  [[ $output == *"$var"* ]]
}

# 1. a keyed call makes local/keys as the caller before the container starts, and the mount stays read-only
keyed_call() {
  mkcheckout keyed
  mkdir -p "$scratch/keys-src"
  run in_checkout keyed env KAS_RUN_TMP_DIR="$scratch/run" PIPELINE_KEYS_DIR="$scratch/keys-src" \
    tools/kas-run.sh build k.yaml
  [ "$status" -eq 0 ]
}

@test "a keyed call makes local/keys as the caller before the container starts" {
  keyed_call
  grep -qx "local=yes keys_owner=$(id -u)" "$log.local"
}

@test "the keys mount stays read-only" {
  keyed_call
  grep -q -- "-v $scratch/keys-src:/work/local/keys:ro" "$log.args"
}

@test "the build-input writers run before the container" {
  keyed_call
  grep -qx "begin writers_ran_first=yes" "$log"
}

@test "the run directory is mounted read-write at the same path" {
  keyed_call
  grep -q -- "-v $scratch/run:$scratch/run " "$log.args"
}

# 2. an unkeyed call makes nothing
@test "a call without PIPELINE_KEYS_DIR makes no local/" {
  mkcheckout unkeyed
  run in_checkout unkeyed tools/kas-run.sh build n.yaml
  [ "$status" -eq 0 ]
  grep -qx "local=no keys_owner=none" "$log.local"
}

# 3. a failed mkdir of local/keys stops before the container and names the path
@test "a failed mkdir of local/keys stops before the container and names the path" {
  [ "$(id -u)" -ne 0 ] || {
    echo "cannot seed an unwritable directory as root; run it as a normal user"
    return 1
  }
  mkcheckout unwritable
  mkdir -p "$scratch/keys-src" "$scratch/unwritable/local"
  chmod 555 "$scratch/unwritable/local"
  run in_checkout unwritable env PIPELINE_KEYS_DIR="$scratch/keys-src" tools/kas-run.sh build k.yaml
  chmod 755 "$scratch/unwritable/local"
  [ "$status" -ne 0 ]
  [ ! -e "$log.local" ]
  [[ $output == *"$scratch/unwritable/local/keys"* ]]
}

# 4. --runtime-args is refused with status 2, and the container never starts
@test "--runtime-args is refused with status 2 and the container never starts" {
  mkcheckout refused
  run in_checkout refused tools/kas-run.sh build x.yaml --runtime-args y
  [ "$status" -eq 2 ]
  [[ $output == *"--runtime-args not allowed"* ]]
  [ ! -e "$log.local" ]
}

# 5. each cache variable, unset or naming a missing directory or a regular file, stops the run before the writers
# and the container, naming the variable
@test "SSTATE_DIR unset stops the run before the writers and the container, naming SSTATE_DIR" {
  refuses_cache SSTATE_DIR unset
}

@test "SSTATE_DIR missing stops the run before the writers and the container, naming SSTATE_DIR" {
  refuses_cache SSTATE_DIR missing
}

@test "SSTATE_DIR file stops the run before the writers and the container, naming SSTATE_DIR" {
  refuses_cache SSTATE_DIR file
}

@test "DL_DIR unset stops the run before the writers and the container, naming DL_DIR" {
  refuses_cache DL_DIR unset
}

@test "DL_DIR missing stops the run before the writers and the container, naming DL_DIR" {
  refuses_cache DL_DIR missing
}

@test "DL_DIR file stops the run before the writers and the container, naming DL_DIR" {
  refuses_cache DL_DIR file
}

# 6. the script takes no place: it calls only `uv run --locked kas-container`, never bench or labgrid-client, so it
# cannot deadlock under `bench exec build`; the teardown of every case checks the same
@test "kas-run.sh calls none of uv (but uv run --locked kas-container), bench, labgrid-client or a kas-container on PATH" {
  keyed_call
  mkcheckout refused
  run in_checkout refused tools/kas-run.sh build x.yaml --runtime-args y
  [ ! -e "$PLACE_CALLS" ]
}
