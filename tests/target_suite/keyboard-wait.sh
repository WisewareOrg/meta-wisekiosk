#!/bin/sh
# Wait for one phase of keyboard.sh and record it.
# Usage: keyboard-wait.sh NAME BOUND_S
#        NAME is device, browser_opened, console, shell or marker.
# Polls until the condition that ends phase NAME holds, then writes `phase NAME <uptime>` to the
# record and exits 0; if BOUND_S seconds pass first, writes `timeout NAME <uptime>` and exits 1.
dir=$(dirname "$0")
record=$dir/record
node=

uptime_s() {
  cut -d' ' -f1 /proc/uptime
}

log() {
  echo "$*" | tee -a "$record"
}

reached() {
  now=$(uptime_s)
  awk -v now="$now" -v target="$1" 'BEGIN { exit !(now >= target) }'
}

# the input device node the virtual keyboard was given
read_node() {
  node=$(sed -n 's|.*: \(/dev/input/event[0-9]*\)$|\1|p' "$dir/device.out")
}

# the pids that hold the file $1 open, one per line
holders_of() {
  words=$(fuser "$1" 2>/dev/null)
  for word in $words; do
    echo "${word%%[!0-9]*}"
  done
}

# whether the condition that ends phase $1 holds
holds() {
  case $1 in
    device)
      read_node
      [ -n "$node" ]
      ;;
    browser_opened)
      browser=$(pidof kiosk-browser)
      holders=$(holders_of "$node")
      [ -n "$browser" ] && printf '%s\n' "$holders" | grep -qx "$browser"
      ;;
    console)
      vt=$(fgconsole)
      [ "$vt" = 2 ] && grep -q 'login:' /dev/vcs2
      ;;
    shell)
      pids=$(holders_of /dev/tty2)
      for pid in $pids; do
        comm=$(cat "/proc/$pid/comm" 2>/dev/null)
        [ "$comm" = sh ] && return 0
      done
      return 1
      ;;
    marker)
      [ -e "$dir/marker" ]
      ;;
  esac
}

name=${1:?usage: keyboard-wait.sh NAME BOUND_S}
bound=${2:?usage: keyboard-wait.sh NAME BOUND_S}
[ "$name" = device ] || read_node
start=$(uptime_s)
limit=$(awk -v t="$start" -v s="$bound" 'BEGIN { print t + s }')
until holds "$name"; do
  if reached "$limit"; then
    now=$(uptime_s)
    log "timeout $name $now"
    exit 1
  fi
  sleep 0.2
done
now=$(uptime_s)
log "phase $name $now"
