#!/bin/sh
# Type at an attached keyboard on the board, one gated phase at a time, and keep a record.
# Usage: keyboard.sh DEVICE_S BROWSER_OPENED_S CONSOLE_S SHELL_S MARKER_S
#        keyboard.sh --chord EVENTS_FILE   (a file name inside /tmp/test-keyboard)
# Creates a virtual keyboard from keyboard.desc, plays chord.events, login.events and
# command.events into it as each phase's condition holds, then removes it. Each phase writes
# `phase <name> <uptime>` to the record, or `timeout <name> <uptime>` and stops if its bound passes.
# After the marker phase it keeps the display driver's state in `panel`.
# `--chord` plays one events file into a new virtual keyboard and removes it.
# Each phase's wait is keyboard-wait.sh, run from the same directory.
set -eu
dir=$(dirname "$0")
record=$dir/record
# shellcheck source-path=SCRIPTDIR
# shellcheck source=keyboard-lib.sh
. "$dir/keyboard-lib.sh"
holder=
node=

# wait_for NAME BOUND_S: run phase NAME's wait, which records the phase or its timeout
wait_for() {
  /bin/sh "$dir/keyboard-wait.sh" "$1" "$2"
}

finish() {
  if [ -n "$holder" ]; then
    kill "$holder" 2>/dev/null || true
    wait "$holder" 2>/dev/null || true
  fi
  exit "${1:-0}"
}

play() {
  evemu-play "$node" <"$dir/$1" || finish 1
}

start_device() {
  evemu-device "$dir/keyboard.desc" >"$dir/device.out" &
  holder=$!
  # shellcheck disable=SC2310 # its own failures are its return value here; -e is meant not to apply inside it
  wait_for device "$1" || finish 1
  read_node
}

if [ "$1" = --chord ]; then
  start_device 10
  play "${2:?usage: keyboard.sh --chord EVENTS_FILE}"
  finish 0
fi

device_s=${1:?usage: keyboard.sh DEVICE_S BROWSER_OPENED_S CONSOLE_S SHELL_S MARKER_S}
browser_opened_s=${2:?}
console_s=${3:?}
shell_s=${4:?}
marker_s=${5:?}

rm -f "$record"
start_device "$device_s"
# shellcheck disable=SC2310 # its own failures are its return value here; -e is meant not to apply inside it
wait_for browser_opened "$browser_opened_s" || finish 1
play chord.events
# shellcheck disable=SC2310 # its own failures are its return value here; -e is meant not to apply inside it
wait_for console "$console_s" || finish 1
play login.events
# shellcheck disable=SC2310 # its own failures are its return value here; -e is meant not to apply inside it
if wait_for shell "$shell_s"; then
  prompt=shell
elif grep -q 'Password:' /dev/vcs2; then
  prompt=password
else
  prompt=none
fi
now=$(uptime_s)
log "prompt $prompt $now"
[ "$prompt" = shell ] || finish 1
sleep 1
play command.events
# shellcheck disable=SC2310 # its own failures are its return value here; -e is meant not to apply inside it
wait_for marker "$marker_s" || finish 1
cp /sys/kernel/debug/dri/0/state "$dir/panel"
finish 0
