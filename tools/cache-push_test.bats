# Unit test for tools/cache-push.sh: a site without a cache server skips the upload, a failed upload is reported
# and does not fail the run, and `bakery` is given the organisation, the project and each directory to upload.
#
#   bats tools/cache-push_test.bats
#
# Runs the SHIPPED script (or the one named by CACHE_PUSH_UNDER_TEST) with a mock `bakery` on PATH that records its
# argv, one call to a line, and exits with $BAKERY_STATUS.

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
  export BAKERY_ORG=an-org BAKERY_PROJECT=a-project SSTATE_DIR=$scratch/sstate DL_DIR=$scratch/downloads
  mkdir -p "$DL_DIR"
  unset BAKERY_SERVER
}

@test "a site with no cache server skips the upload and succeeds" {
  run sh "$shipped"
  [ "$status" -eq 0 ]
  [ ! -e "$CALLS" ]
}

@test "the sstate and the downloads are uploaded to the organisation's project" {
  BAKERY_SERVER=cache.invalid run sh "$shipped"
  [ "$status" -eq 0 ]
  [ "$(cat "$CALLS")" = "$(printf '%s\n' "sstate push an-org a-project $SSTATE_DIR" "downloads push an-org a-project $DL_DIR")" ]
}

@test "the npm packages and the uninative tarball, which BitBake keeps in directories of their own, are uploaded too" {
  mkdir -p "$DL_DIR/npm2" "$DL_DIR/uninative/a-checksum" "$DL_DIR/git2/a-repository"
  BAKERY_SERVER=cache.invalid run sh "$shipped"
  [ "$status" -eq 0 ]
  grep -qx "downloads push an-org a-project $DL_DIR/npm2" "$CALLS"
  grep -qx "downloads push an-org a-project $DL_DIR/uninative/a-checksum" "$CALLS"
  [ "$(grep -c git2 "$CALLS")" -eq 0 ]
}

@test "a failed upload is reported with its status, the others are still tried, and the run succeeds" {
  BAKERY_SERVER=cache.invalid BAKERY_STATUS=3 run sh "$shipped"
  [ "$status" -eq 0 ]
  [[ $output == *"sstate"*"failed with status 3"* ]]
  [[ $output == *"downloads"*"failed with status 3"* ]]
  [ "$(grep -c push "$CALLS")" -eq 2 ]
}
