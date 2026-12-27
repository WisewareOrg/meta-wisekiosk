# shellcheck shell=bash
# Test library for the bats files that run a shipped busybox script: sourced by `load`, never run.
#
# use_busybox links every applet of the busybox on PATH under $BATS_TEST_TMPDIR/applets, the board's layout, sets
# `applets` to that directory, and fails the setup unless its sh is BusyBox. A case runs the script under test as
# `env -i PATH=<applets> "$applets/sh" <script>`, so no command comes from the host.

use_busybox() {
  local bb name names banner
  bb=$(command -v busybox) || {
    echo "busybox is not on PATH: run mise install" >&2
    return 1
  }
  names=$("$bb" --list)
  applets=$BATS_TEST_TMPDIR/applets
  mkdir -p "$applets"
  for name in $names; do
    ln -s "$bb" "$applets/$name"
  done
  banner=$("$applets/sh" --help 2>&1 | head -n 1) || true
  case $banner in
    "BusyBox v"*) ;;
    *)
      echo "the applet sh is not busybox: $banner" >&2
      return 1
      ;;
  esac
}
