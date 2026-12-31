# Unit test for tools/flash.sh: the card image Jenkins built from a commit is downloaded and written to the device.
#
#   bats tools/flash_test.bats
#
# Runs the SHIPPED script (or the one named by FLASH_UNDER_TEST) in a scratch directory. Every outside command it calls
# (`curl`, `sudo`, `lsblk`, `partx`, `dd`, and the venv's python that runs bmaptool) is a mock in that directory, first
# on PATH, that appends its argv to one log. No device is read or written.

setup() {
  local root name
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  shipped=${FLASH_UNDER_TEST:-$root/tools/flash.sh}
  work=$BATS_TEST_TMPDIR/work
  mkdir -p "$work/bin" "$work/.venv/bin"
  export CALLS=$work/calls
  for name in curl sudo lsblk partx dd; do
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
      printf '%s' "${JENKINS_REPLY:-<run>https://ci.invalid/job/a/5/</run>}"
    elif [[ -n ${DOWNLOAD_FAILS:-} ]]; then
      exit 22
    fi
    ;;
  partx) echo 2048 ;;
  sudo)
    [[ $1 == -A ]] && shift
    exec "$@"
    ;;
esac
MOCK
    chmod +x "$work/bin/$name"
  done
  cat >"$work/.venv/bin/python" <<'MOCK'
#!/usr/bin/env bash
{
  printf 'python'
  printf ' %s' "$@"
  echo
} >>"$CALLS"
MOCK
  chmod +x "$work/.venv/bin/python"
  export PATH=$work/bin:$PATH
  load ../meta-wisekiosk/recipes-core/testing/bash.sh
  use_pinned_bash "$root/mise.toml"
  export JENKINS_FOLDER_URL=https://ci.invalid/job/folder JENKINS_LOGIN=made-up-user:made-up-token
  unset SUDO_ASKPASS
  cd "$work"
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

@test "Jenkins is asked for the run that kept this machine's image of this commit" {
  run bash "$shipped" pi abc123 /dev/mock-card
  [ "$status" -eq 0 ]
  grep -qF "https://ci.invalid/job/folder/api/xml" "$CALLS"
  grep -qF "fileName='pi-abc123.wic.bz2'" "$CALLS"
}

@test "the image and its block map are downloaded from that run into build/card" {
  run bash "$shipped" pi abc123 /dev/mock-card
  [ "$status" -eq 0 ]
  grep -qF -- "--output-dir build/card" "$CALLS"
  grep -qF "https://ci.invalid/job/a/5/artifact/build/out/pi-abc123.wic.{bz2,bmap}" "$CALLS"
}

@test "the login reaches no command line" {
  run bash "$shipped" pi abc123 /dev/mock-card
  [ "$status" -eq 0 ]
  ! grep -qF "made-up-token" "$CALLS"
}

@test "the downloaded image is written to the device by bmaptool as root" {
  run bash "$shipped" pi abc123 /dev/mock-card
  [ "$status" -eq 0 ]
  grep -qxF "sudo .venv/bin/python -B -m bmaptool copy --removable-device build/card/pi-abc123.wic.bz2 \
/dev/mock-card" "$CALLS"
  grep -qxF "python -B -m bmaptool copy --removable-device build/card/pi-abc123.wic.bz2 /dev/mock-card" "$CALLS"
}

@test "the gap before the first partition is zeroed after the image is written" {
  run bash "$shipped" pi abc123 /dev/mock-card
  [ "$status" -eq 0 ]
  local dd_line write_line
  dd_line=$(grep -n "^dd " "$CALLS" | cut -d: -f1)
  write_line=$(grep -n "^python " "$CALLS" | cut -d: -f1)
  grep -qxF "dd if=/dev/zero of=/dev/mock-card bs=512 seek=1 count=2047 conv=fsync status=none" "$CALLS"
  [ "$dd_line" -gt "$write_line" ]
}

@test "sudo asks through the askpass program when one is set" {
  SUDO_ASKPASS=/askpass run bash "$shipped" pi abc123 /dev/mock-card
  [ "$status" -eq 0 ]
  grep -qxF "sudo -A .venv/bin/python -B -m bmaptool copy --removable-device build/card/pi-abc123.wic.bz2 \
/dev/mock-card" "$CALLS"
}

@test "a failed download exits non-zero and writes nothing to the device" {
  DOWNLOAD_FAILS=1 run bash "$shipped" pi abc123 /dev/mock-card
  [ "$status" -ne 0 ]
  [[ $(cat "$CALLS") != *sudo* ]]
}
