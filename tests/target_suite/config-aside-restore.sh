#!/bin/sh
# Puts back the config `Config.boot_without_config` set aside:
# `config-aside-restore <config> <aside> <counter> <unit file>`.
# Run at boot by the unit, and by the test host. A run with the counter at 1 is the boot the test
# observes: it sets the counter to 0 and puts nothing back. Any other run moves <aside> over <config>,
# then disables and removes the unit, the counter and this script; a failed move leaves them all, so
# the next run tries again.

set -eu
config=$1
aside=$2
counter=$3
unit_file=$4

count=$(cat "$counter" 2>/dev/null) || count=
if [ "$count" = 1 ]; then
  echo 0 >"$counter"
  exit 0
fi
if [ -e "$aside" ]; then
  mv -f "$aside" "$config" || exit 1
fi
systemctl disable --no-reload "$(basename "$unit_file")"
rm -f "$unit_file" "$counter" "$0"
