# Unit test for tools/cache-push.sh: a site without a cache server skips the upload, a failed upload is reported
# and does not fail the run, and `bakery` is given the organisation, the project and the sstate directory.
#
#   bats tools/cache-push_test.bats
#
# Runs the SHIPPED script (or the one named by CACHE_PUSH_UNDER_TEST) with a mock `bakery` on PATH that records its
# argv and exits with $BAKERY_STATUS.

setup() {
  local root
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  shipped=${CACHE_PUSH_UNDER_TEST:-$root/tools/cache-push.sh}
  scratch=$BATS_TEST_TMPDIR
  mkdir -p "$scratch/bin"
  export CALLS=$scratch/calls
  cat >"$scratch/bin/bakery" <<'MOCK'
#!/bin/sh
printf '%s\n' "$@" > "$CALLS"
exit "${BAKERY_STATUS:-0}"
MOCK
  chmod +x "$scratch/bin/bakery"
  export PATH=$scratch/bin:$PATH
  export BAKERY_ORG=an-org BAKERY_PROJECT=a-project SSTATE_DIR=$scratch/sstate
  unset BAKERY_SERVER DL_DIR
}

@test "a site with no cache server skips the upload and succeeds" {
  run sh "$shipped"
  [ "$status" -eq 0 ]
  [ ! -e "$CALLS" ]
}

@test "bakery is given the organisation, the project and the sstate directory" {
  BAKERY_SERVER=cache.invalid run sh "$shipped"
  [ "$(cat "$CALLS")" = "$(printf '%s\n' sstate push an-org a-project "$SSTATE_DIR")" ]
}

@test "a failed upload is reported with its status and the run still succeeds" {
  BAKERY_SERVER=cache.invalid BAKERY_STATUS=3 run sh "$shipped"
  [ "$status" -eq 0 ]
  [[ $output == *"failed with status 3"* ]]
}
