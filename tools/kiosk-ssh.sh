#!/usr/bin/env bash
# One non-interactive command on a board.
#
#   tools/kiosk-ssh.sh <board> 'uptime -p'
#   tools/kiosk-ssh.sh <board> 'bash -s' <<'EOF'   # a script, still one round trip
#   systemctl is-active kiosk
#   cut -d' ' -f1 /proc/loadavg
#   EOF
#
# <board> is the board's name or address on the network. Every call is its own session: batch a
# session's reads into one `bash -s` script.
#
# A terminal on stdin is replaced by /dev/null.
#
# A backgrounded SSH command often exits 1 even when the work succeeded; query state afterwards.
set -euo pipefail

BOARD=${1:?usage: kiosk-ssh.sh <board> <command>}
shift

[[ "$#" -gt 0 ]] || {
  echo "usage: kiosk-ssh.sh <board> <command>" >&2; exit 2
}

[[ -t 0 ]] && exec </dev/null
# Each slot makes its own host key, so a board's key changes with its image.
exec ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR \
  -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 "root@$BOARD" "$@"
