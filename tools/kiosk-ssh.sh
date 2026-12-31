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
# from outside a hold on the place, or while a job holds it, is refused by labgrid before any ssh.
# A hand `bench exec` hold is the caller's own user, so another shell of that user is let through.
# Run it under `uv run --locked bench exec <place> --`, or from a job. Every call is its own session:
# batch a session's reads into one `bash -s` script.
#
# A terminal on stdin is replaced by /dev/null: labgrid-client ssh asks for a pty when stdin is a
# terminal, which would turn the remote output's newlines into CRLF.
#
# A backgrounded SSH command often exits 1 even when the work succeeded; query state afterwards.
set -euo pipefail

PLACE=${1:?usage: kiosk-ssh.sh <place> <command>}
shift

[[ "$#" -gt 0 ]] || {
  echo "usage: kiosk-ssh.sh <place> <command>" >&2; exit 2
}

[[ -t 0 ]] && exec </dev/null
script_dir=$(dirname "$0")
tree=$(cd "$script_dir/.." && pwd)
exec uv run --locked --quiet --project "$tree" labgrid-client -p "$PLACE" ssh "$@"
