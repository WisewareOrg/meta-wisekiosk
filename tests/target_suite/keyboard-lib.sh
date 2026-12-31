# shellcheck shell=sh
# Sourced by keyboard.sh and keyboard-wait.sh, which set dir and record before sourcing it.

uptime_s() {
  cut -d' ' -f1 /proc/uptime
}

log() {
  # shellcheck disable=SC2154 # record is set by the scripts that source this file, before the `.` line
  echo "$*" | tee -a "$record"
}

# the input device node the virtual keyboard was given
read_node() {
  # shellcheck disable=SC2154,SC2034 # dir is set by the sourcing scripts; they read node after read_node
  node=$(sed -n 's|.*: \(/dev/input/event[0-9]*\)$|\1|p' "$dir/device.out")
}
