#!/usr/bin/env bash
# One non-interactive command on a board, through labgrid on the place the caller holds.
#
#   tools/kiosk-ssh.sh <place> 'uptime -p'
#   tools/kiosk-ssh.sh <place> 'bash -s' <<'EOF'   # a script, still one round trip
#   systemctl is-active kiosk
#   cut -d' ' -f1 /proc/loadavg
#   EOF
#
# Runs `labgrid-client -p <place> ssh`, so labgrid's own driver is the one way into a board: a call
# from outside a hold on the place, or while another job holds it, is refused by labgrid before any
# ssh. Run it under `bench exec <place> --`, or from a job. labgrid's driver keeps one connection
# open, so a batch of reads costs one session either way; `bash -s` still saves round trips.
#
# A terminal on stdin is replaced by /dev/null: labgrid-client ssh asks for a pty when stdin is a
# terminal, which would turn the remote output's newlines into CRLF.
#
# A backgrounded SSH command often exits 1 even when the work succeeded; query state afterwards.
set -uo pipefail

PLACE=${1:?usage: kiosk-ssh.sh <place> <command>}
shift

[ "$#" -gt 0 ] || { echo "usage: kiosk-ssh.sh <place> <command>" >&2; exit 2; }

[ -t 0 ] && exec </dev/null
exec uv run --locked --quiet --project "$(cd "$(dirname "$0")/.." && pwd)" labgrid-client -p "$PLACE" ssh -- "$@"
