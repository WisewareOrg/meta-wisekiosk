# Unit test for tools/cache-push.sh: a site without a cache server skips the upload, a failed upload is reported
# and does not fail the run, and `bakery` is given the organisation, the project, the sstate directory and the
# downloads folders.
#
#   bats tools/cache-push_test.bats
#
# Runs the SHIPPED script (or the one named by CACHE_PUSH_UNDER_TEST) with a mock `bakery` on PATH that records its
# argv, one line a call, and exits with $BAKERY_STATUS.

setup() {
  local root
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  shipped=${CACHE_PUSH_UNDER_TEST:-$root/tools/cache-push.sh}
  scratch=$BATS_TEST_TMPDIR
  mkdir -p "$scratch/bin"
  export CALLS=$scratch/calls
  cat >"$scratch/bin/bakery" <<'MOCK'
#!/bin/sh
echo "$*" >> "$CALLS"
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
  [ "$(cat "$CALLS")" = "sstate push an-org a-project $SSTATE_DIR" ]
}

@test "the downloads folder and each folder under uninative are uploaded too" {
  mkdir -p "$scratch/dl/uninative/h1" "$scratch/dl/uninative/h2"
  touch "$scratch/dl/uninative/a-file"
  BAKERY_SERVER=cache.invalid DL_DIR=$scratch/dl run sh "$shipped"
  [ "$(cat "$CALLS")" = "$(printf '%s\n' \
    "sstate push an-org a-project $SSTATE_DIR" \
    "downloads push an-org a-project $scratch/dl" \
    "downloads push an-org a-project $scratch/dl/uninative/h1" \
    "downloads push an-org a-project $scratch/dl/uninative/h2")" ]
}

@test "a failed upload is reported with its status and the run still succeeds" {
  mkdir "$scratch/dl"
  BAKERY_SERVER=cache.invalid BAKERY_STATUS=3 DL_DIR=$scratch/dl run sh "$shipped"
  [ "$status" -eq 0 ]
  [[ $output == *"sstate upload of $SSTATE_DIR failed with status 3"* ]]
  [[ $output == *"downloads upload of $scratch/dl failed with status 3"* ]]
}
