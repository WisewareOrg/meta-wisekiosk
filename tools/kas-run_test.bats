# Unit test for tools/kas-run.sh: the keys link, the cache check, the writers and the one `kas` it runs.
#
#   bats tools/kas-run_test.bats
#
# Runs the SHIPPED script (or the one named by KAS_RUN_UNDER_TEST) from scratch checkouts. The script ends in
# `PATH=<the system directories> exec "$PWD/.venv/bin/kas" "$@"`: the kas the checkout's lock pins, run with only the
# system directories as its PATH. Each scratch copy has that directory list replaced by one scratch directory, and the
# case fails if the replacement did not apply. A decoy `kas` on the caller's PATH and one in that scratch directory
# fail and record their calls. The mock `kas`, in each checkout's `.venv/bin`, records its arguments, whether the
# writers and `uv` had run, whether `local/keys` is a link to a directory holding a marker file, and the VIRTUAL_ENV and
# PATH it was given. A mock `uv` on the caller's PATH records its arguments and whether the writers had run. Mocked
# besides are the build-input writers. HOME is a scratch directory; nothing touches a real build.
#
# A case fails when run as root, where the unwritable directory the failed-link case makes does not deny a write.

setup() {
  local root
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  shipped=${KAS_RUN_UNDER_TEST:-$root/tools/kas-run.sh}
  scratch=$BATS_TEST_TMPDIR
  unset PIPELINE_KEYS_DIR
  export HOME=$scratch/home
  export SSTATE_DIR=$scratch/sstate DL_DIR=$scratch/downloads
  mkdir -p "$HOME" "$scratch/bin" "$scratch/sysbin" "$SSTATE_DIR" "$DL_DIR"
  log=$scratch/log
  export LOG=$log
  export DECOY_CALLS=$scratch/decoy-calls

  cat >"$scratch/kas-mock" <<'MOCK'
#!/bin/sh
echo "begin writers_ran_first=$([ -e "$LOG.writers" ] && echo yes || echo no) uv_ran_first=$([ -e "$LOG.uv" ] && echo yes || echo no)" >> "$LOG"
echo "keys=$([ -L local/keys ] && echo link || echo none) marker=$([ -e local/keys/marker ] && echo yes || echo no)" >> "$LOG.local"
echo "venv=${VIRTUAL_ENV:-unset}" >> "$LOG.local"
echo "path=$PATH" >> "$LOG.local"
printf '%s\n' "$@" >> "$LOG.args"
exit "${MOCK_KAS_STATUS:-0}"
MOCK
  # shellcheck disable=SC2016 # the decoy expands its own arguments
  printf '#!/bin/sh\necho "kas $*" >> "$DECOY_CALLS"\nexit 99\n' >"$scratch/bin/kas"
  cp "$scratch/bin/kas" "$scratch/sysbin/kas"
  # shellcheck disable=SC2016 # the mock expands its own variables
  printf '#!/bin/sh\necho "uv $* writers_ran=$([ -e "$LOG.writers" ] && echo yes || echo no)" >> "$LOG.uv"\nexit "${MOCK_UV_STATUS:-0}"\n' >"$scratch/bin/uv"
  chmod +x "$scratch/bin/"* "$scratch/sysbin/"*
  export PATH=$scratch/bin:$PATH
  load ../meta-wisekiosk/recipes-core/testing/bash.sh
  use_pinned_bash "$root/mise.toml"
}

teardown() {
  chmod -R u+rwx "$scratch" 2>/dev/null || true
}

# a scratch checkout of the script, its system directories replaced, and its mocked build-input writers
mkcheckout() {
  mkdir -p "$scratch/$1/.venv/bin" "$scratch/$1/tools" "$scratch/$1/meta-wisekiosk/classes" "$scratch/$1/meta-wisekiosk/recipes-wisekiosk/wisekiosk"
  sed "s|^PATH=[^ ]* exec |PATH=$scratch/sysbin exec |" "$shipped" >"$scratch/$1/tools/kas-run.sh"
  grep -q "^PATH=$scratch/sysbin exec " "$scratch/$1/tools/kas-run.sh" || {
    echo "the script's final PATH=<directories> exec <kas> line was not found to replace"
    return 1
  }
  cp "$scratch/kas-mock" "$scratch/$1/.venv/bin/kas"
  # shellcheck disable=SC2016 # the mock expands its own variable
  printf '#!/bin/sh\necho writer >> "$LOG.writers"\nexit "${MOCK_WRITER_STATUS:-0}"\n' >"$scratch/$1/meta-wisekiosk/classes/write-build-rev.sh"
  : >"$scratch/$1/meta-wisekiosk/recipes-wisekiosk/wisekiosk/app-deps.py"
  chmod +x "$scratch/$1/.venv/bin/kas" "$scratch/$1/tools/"*.sh "$scratch/$1/meta-wisekiosk/classes/"*.sh
}

# in_checkout NAME COMMAND... -- runs the command from inside the named scratch checkout
in_checkout() {
  local dir=$1
  shift
  (cd "$scratch/$dir" && "$@")
}

# assert_refuses_cache VAR HOW -- the run with the cache variable unset, missing or a regular file stops before the
# writers and kas and names the variable
assert_refuses_cache() {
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

# 1. a checkout whose local/keys links to another keys directory already, and the keyed call made in it
seed_keyed_checkout() {
  mkcheckout keyed
  mkdir -p "$scratch/keys-src" "$scratch/keys-old" "$scratch/keyed/local"
  : >"$scratch/keys-src/marker"
  ln -s "$scratch/keys-old" "$scratch/keyed/local/keys"
}

run_keyed_call() {
  run in_checkout keyed env VIRTUAL_ENV=/some/venv PIPELINE_KEYS_DIR="$scratch/keys-src" \
    tools/kas-run.sh build 'k.yaml:o.yaml' --flag 'two words'
}

@test "a keyed call links local/keys to PIPELINE_KEYS_DIR before kas runs, replacing the link there" {
  seed_keyed_checkout
  run_keyed_call
  [ "$status" -eq 0 ]
  grep -qx "keys=link marker=yes" "$log.local"
}

@test "the build-input writers run before kas" {
  seed_keyed_checkout
  run_keyed_call
  [ "$status" -eq 0 ]
  grep -q "^begin writers_ran_first=yes " "$log"
}

@test "kas gets the arguments as given" {
  seed_keyed_checkout
  run_keyed_call
  [ "$status" -eq 0 ]
  [ "$(cat "$log.args")" = "$(printf '%s\n' build k.yaml:o.yaml --flag 'two words')" ]
}

@test "kas runs without the caller's VIRTUAL_ENV" {
  seed_keyed_checkout
  run_keyed_call
  [ "$status" -eq 0 ]
  grep -qx "venv=unset" "$log.local"
}

@test "kas is the checkout's .venv/bin/kas, not one in the system directories or on the caller's PATH" {
  seed_keyed_checkout
  run_keyed_call
  [ "$status" -eq 0 ]
  [ ! -e "$DECOY_CALLS" ]
  [ -e "$log.local" ]
}

@test "kas gets the system directories as its PATH and nothing else" {
  seed_keyed_checkout
  run_keyed_call
  [ "$status" -eq 0 ]
  grep -qx "path=$scratch/sysbin" "$log.local"
}

@test "uv syncs the locked environment, quietly, before the writers and kas" {
  seed_keyed_checkout
  run_keyed_call
  [ "$status" -eq 0 ]
  grep -qx "uv sync --locked --quiet writers_ran=no" "$log.uv"
  grep -qx "begin writers_ran_first=yes uv_ran_first=yes" "$log"
}

@test "a failing uv ends the run with its status, and neither the writers nor kas run" {
  mkcheckout failing-uv
  run in_checkout failing-uv env MOCK_UV_STATUS=5 tools/kas-run.sh build f.yaml
  [ "$status" -eq 5 ]
  [ ! -e "$log.writers" ]
  [ ! -e "$log" ]
}

# 2. an unkeyed call makes nothing
@test "a call without PIPELINE_KEYS_DIR makes no local/" {
  mkcheckout unkeyed
  run in_checkout unkeyed tools/kas-run.sh build n.yaml
  [ "$status" -eq 0 ]
  grep -qx "keys=none marker=no" "$log.local"
  [ ! -e "$scratch/unkeyed/local" ]
}

# 3. a keys link that cannot be made stops before kas
@test "an unwritable local/ stops before kas" {
  [ "$(id -u)" -ne 0 ] || {
    echo "cannot seed an unwritable directory as root; run it as a normal user"
    return 1
  }
  mkcheckout unwritable
  mkdir -p "$scratch/keys-src" "$scratch/unwritable/local"
  chmod 555 "$scratch/unwritable/local"
  run in_checkout unwritable env PIPELINE_KEYS_DIR="$scratch/keys-src" tools/kas-run.sh build k.yaml
  [ "$status" -ne 0 ]
  [ ! -e "$log.local" ]
}

@test "a local/keys that is a directory stops before kas, and no link is made inside it" {
  mkcheckout directory
  mkdir -p "$scratch/keys-src" "$scratch/directory/local/keys"
  run in_checkout directory env PIPELINE_KEYS_DIR="$scratch/keys-src" tools/kas-run.sh build k.yaml
  [ "$status" -ne 0 ]
  [ ! -e "$log.local" ]
  [ -z "$(ls -A "$scratch/directory/local/keys")" ]
}

# 4. no arguments is refused with status 2 and the usage, and kas never runs
@test "no arguments is refused with status 2 and the usage, and kas never runs" {
  mkcheckout refused
  run in_checkout refused tools/kas-run.sh
  [ "$status" -eq 2 ]
  [[ $output == "Usage: tools/kas-run.sh"* ]]
  [ ! -e "$log.local" ]
}

# 5. each cache variable, unset or naming a missing directory or a regular file, stops the run before the writers
# and kas, naming the variable
@test "SSTATE_DIR unset stops the run before the writers and kas, naming SSTATE_DIR" {
  assert_refuses_cache SSTATE_DIR unset
}

@test "SSTATE_DIR missing stops the run before the writers and kas, naming SSTATE_DIR" {
  assert_refuses_cache SSTATE_DIR missing
}

@test "SSTATE_DIR file stops the run before the writers and kas, naming SSTATE_DIR" {
  assert_refuses_cache SSTATE_DIR file
}

@test "DL_DIR unset stops the run before the writers and kas, naming DL_DIR" {
  assert_refuses_cache DL_DIR unset
}

@test "DL_DIR missing stops the run before the writers and kas, naming DL_DIR" {
  assert_refuses_cache DL_DIR missing
}

@test "DL_DIR file stops the run before the writers and kas, naming DL_DIR" {
  assert_refuses_cache DL_DIR file
}

# 6. what kas or a writer ends with is the run's end
@test "kas's own exit status is the run's" {
  mkcheckout failing
  run in_checkout failing env MOCK_KAS_STATUS=7 tools/kas-run.sh build f.yaml
  [ "$status" -eq 7 ]
  grep -q "^begin writers_ran_first=yes " "$log"
}

@test "a failing writer ends the run with a non-zero status and kas is not run" {
  mkcheckout failing-writer
  run in_checkout failing-writer env MOCK_WRITER_STATUS=3 tools/kas-run.sh build f.yaml
  [ "$status" -ne 0 ]
  [ ! -e "$log" ]
}
