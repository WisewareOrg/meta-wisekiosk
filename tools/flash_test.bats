# Unit test for tools/flash.sh: the card image Jenkins built from a commit is downloaded and written to the device.
#
#   bats tools/flash_test.bats
#
# Runs the SHIPPED script (or the one named by FLASH_UNDER_TEST) in a scratch directory. Every outside command it calls
# (`curl`, `sudo`, `lsblk`, `partx`, `dd`, `bzip2`, and the venv's python that runs bmaptool) is a mock in that
# directory, first on PATH, that appends its argv to one log. No device is read or written.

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

@test "the image and its block map are downloaded, logged in, from that run into build/card" {
  flash
  assert_called "--expand-user {{JENKINS_LOGIN}} --fail-early --create-dirs --output-dir build/card"
  assert_called "https://ci.invalid/job/a/5/artifact/build/out/pi-abc123.wic.{bz2,bmap}"
}

@test "the image is written, and the gap before the first partition zeroed after it, all as root" {
  local image=build/card/pi-abc123.wic.bz2
  flash
  assert_called "sudo .venv/bin/python -B -m bmaptool copy --removable-device $image /dev/mock-card"
  ! grep -qF -- --nobmap "$CALLS"
  assert_called "sudo partx --raw --noheadings --nr 1 --output START /dev/mock-card"
  assert_called "sudo dd if=/dev/zero of=/dev/mock-card bs=512 seek=1 count=2047 conv=fsync status=none"
  [ "$(grep -n '^python ' "$CALLS" | cut -d: -f1)" -lt "$(grep -n '^dd ' "$CALLS" | cut -d: -f1)" ]
}

@test "--clean writes the whole image, empty space included, as root, to the same device" {
  flash --clean
  assert_called "sudo .venv/bin/python -B -m bmaptool copy"
  assert_called " --nobmap "
  assert_called " --removable-device "
  assert_called " build/card/pi-abc123.wic.bz2 /dev/mock-card"
}

@test "--clean refuses an image that fails bzip2's test, before anything runs through sudo" {
  BZIP2_FAILS=1 run bash "$shipped" pi abc123 /dev/mock-card --clean
  [ "$status" -ne 0 ]
  assert_called "bzip2 --test build/card/pi-abc123.wic.bz2"
  ! grep -q '^sudo ' "$CALLS"
}

@test "an unknown fourth argument exits non-zero with the usage and runs nothing" {
  run bash "$shipped" pi abc123 /dev/mock-card --wipe
  [ "$status" -ne 0 ]
  [[ $output == *usage* ]]
  [ ! -e "$CALLS" ]
}

@test "sudo asks through the askpass program when one is set" {
  SUDO_ASKPASS=/askpass flash
  assert_called "sudo -A .venv/bin/python"
  assert_called "sudo -A partx"
  assert_called "sudo -A dd"
}

@test "a failed query, download or write exits non-zero and leaves the device's first sectors alone" {
  local failure
  for failure in QUERY_FAILS DOWNLOAD_FAILS WRITE_FAILS; do
    rm -f "$CALLS"
    env "$failure=1" bash "$shipped" pi abc123 /dev/mock-card && return 1
    ! grep -q '^dd ' "$CALLS" || {
      echo "$failure: dd ran"
      return 1
    }
  done
}
