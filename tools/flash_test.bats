# Unit test for tools/flash.sh: the card image Jenkins built from a commit is downloaded and written to the device.
#
#   bats tools/flash_test.bats
#
# Runs the SHIPPED script (or the one named by FLASH_UNDER_TEST) in a scratch directory. Every outside command it calls
# (`curl`, `sudo`, `lsblk`, `bzip2`, and the venv's python that runs bmaptool) is a mock in that directory, first on
# PATH, that appends its argv to one log. `partx` and `dd`, which it does not call, are mocks too, so that a call to
# either could never reach a device. No device is read or written.

setup() {
  local root name
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  shipped=${FLASH_UNDER_TEST:-$root/tools/flash.sh}
  work=$BATS_TEST_TMPDIR/work
  mkdir -p "$work/bin" "$work/.venv/bin"
  export CALLS=$work/calls
  for name in curl sudo lsblk partx dd bzip2; do
    cat >"$work/bin/$name" <<'MOCK'
#!/usr/bin/env bash
{
  printf '%s' "${0##*/}"
  printf ' %s' "$@"
  echo
} >>"$CALLS"
case ${0##*/} in
  curl)
    if [[ " $* " == *" --get "* ]]; then
      [[ -n ${QUERY_FAILS:-} ]] && exit 22
      printf '%s' "${JENKINS_REPLY:-<run>https://ci.invalid/job/a/5/</run>}"
    elif [[ -n ${DOWNLOAD_FAILS:-} ]]; then
      exit 22
    fi
    ;;
  partx) echo 2048 ;;
  python) [[ -z ${WRITE_FAILS:-} ]] ;;
  bzip2) [[ -z ${BZIP2_FAILS:-} ]] ;;
  sudo)
    [[ $1 == -A ]] && shift
    exec "$@"
    ;;
esac
MOCK
    chmod +x "$work/bin/$name"
  done
  cp "$work/bin/dd" "$work/.venv/bin/python"
  export PATH=$work/bin:$PATH
  load ../meta-wisekiosk/recipes-core/testing/bash.sh
  use_pinned_bash "$root/mise.toml"
  export JENKINS_FOLDER_URL=https://ci.invalid/job/folder JENKINS_LOGIN=made-up-user:made-up-token
  unset SUDO_ASKPASS
  cd "$work"
}

# flash [ARG...] -- a successful run of the shipped script for a made-up machine, commit and device
flash() {
  run bash "$shipped" pi abc123 /dev/mock-card "$@"
  [ "$status" -eq 0 ] || {
    echo "$output"
    return 1
  }
}

# assert_called TEXT -- some mock was called with TEXT in its line
assert_called() {
  grep -qF -- "$1" "$CALLS" || {
    echo "not called: $1"
    cat "$CALLS"
    return 1
  }
}

@test "a missing device exits non-zero with the usage and runs nothing" {
  run bash "$shipped" pi abc123
  [ "$status" -ne 0 ]
  [[ $output == *usage* ]]
  [ ! -e "$CALLS" ]
}

@test "a commit Jenkins kept no image of exits 1 naming it, with nothing downloaded or written" {
  JENKINS_REPLY='<run/>' run bash "$shipped" pi abc123 /dev/mock-card
  [ "$status" -eq 1 ]
  [[ $output == *"no pi card image of commit abc123"* ]]
  [[ $(cat "$CALLS") != *sudo* ]]
  [[ $(cat "$CALLS") != *--remote-name* ]]
}

@test "Jenkins is asked, logged in, for the run that kept this machine's image of this commit" {
  flash
  assert_called "--expand-user {{JENKINS_LOGIN}} --silent --get https://ci.invalid/job/folder/api/xml"
  assert_called "fileName='pi-abc123.wic.bz2'"
  ! grep -qF "made-up-token" "$CALLS"
}

@test "the image alone is downloaded, logged in, from that run into build/card" {
  flash
  assert_called "--expand-user {{JENKINS_LOGIN}} --create-dirs --output-dir build/card"
  assert_called "https://ci.invalid/job/a/5/artifact/build/out/pi-abc123.wic.bz2"
  ! grep -qF ".wic.bmap" "$CALLS"
}

@test "the downloaded image is tested, then written whole to the device as root, and nothing else is written" {
  flash
  assert_called "bzip2 --test build/card/pi-abc123.wic.bz2"
  assert_called "sudo .venv/bin/python -B -m bmaptool copy --nobmap --removable-device build/card/pi-abc123.wic.bz2 \
/dev/mock-card"
  [ "$(grep -n '^bzip2 ' "$CALLS" | cut -d: -f1)" -lt "$(grep -n '^sudo ' "$CALLS" | cut -d: -f1)" ]
  ! grep -qE '^(partx|dd) |^sudo (-A )?(partx|dd) ' "$CALLS"
}

@test "any fourth argument exits non-zero with the usage and runs nothing" {
  local argument
  for argument in --clean --wipe; do
    rm -f "$CALLS"
    run bash "$shipped" pi abc123 /dev/mock-card "$argument"
    [ "$status" -ne 0 ]
    [[ $output == *usage* ]]
    [ ! -e "$CALLS" ]
  done
}

@test "sudo asks through the askpass program when one is set" {
  SUDO_ASKPASS=/askpass flash
  assert_called "sudo -A .venv/bin/python"
}

@test "a failed query, download or image test exits non-zero before sudo, and a failed write exits non-zero" {
  local failure
  for failure in QUERY_FAILS DOWNLOAD_FAILS BZIP2_FAILS WRITE_FAILS; do
    rm -f "$CALLS"
    env "$failure=1" bash "$shipped" pi abc123 /dev/mock-card && return 1
    [ "$failure" = WRITE_FAILS ] || ! grep -q '^sudo ' "$CALLS" || {
      echo "$failure: sudo ran"
      return 1
    }
  done
}
