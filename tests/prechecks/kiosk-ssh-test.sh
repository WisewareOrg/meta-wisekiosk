#!/usr/bin/env bash
# Self-test for tools/kiosk-ssh.sh: the one way into a board runs `labgrid-client` on the named place.
#
#   tests/prechecks/kiosk-ssh-test.sh
#
# Runs the SHIPPED script (or the one named by KIOSK_SSH_UNDER_TEST) with a stand-in `labgrid-client` that
# records its argv, whether its stdin is a terminal and what it read, and exits with $STATUS. A stand-in `uv`
# on PATH records the words before `labgrid-client`, the launcher's own flags, and hands the rest to the
# stand-in. A stand-in `ssh` on PATH records any call and fails: the script must not reach for ssh itself.
#
# Cases: the launcher runs the tree's pinned `labgrid-client` (`run --locked --quiet --project <tree>`); the
# argv is `-p <place> ssh <command words>`, one word per argument and no `--` of its own, as labgrid's driver adds one; a terminal on stdin is
# replaced by /dev/null before labgrid-client runs; a piped stdin reaches it; its exit status is the script's.
#
# Exit: 0 every case passed; 1 a case failed.
set -u

root=$(cd "$(dirname "$0")/../.." && pwd)
shipped=${KIOSK_SSH_UNDER_TEST:-$root/tools/kiosk-ssh.sh}
scratch=$(mktemp -d)
trap 'rc=$?; [ "$rc" -eq 0 ] && rm -rf "$scratch" || echo "kiosk-ssh-test: scratch kept at $scratch"' EXIT
mkdir -p "$scratch/bin"
export CALLS=$scratch/calls STDIN_SEEN=$scratch/stdin

cat > "$scratch/bin/labgrid-client" <<'STUB'
#!/bin/bash
printf '%s\n' "$@" > "$CALLS"
if [ -t 0 ]; then echo tty > "$CALLS.tty"; else echo notty > "$CALLS.tty"; cat > "$STDIN_SEEN" 2>/dev/null; fi
exit "${STATUS:-0}"
STUB
cat > "$scratch/bin/uv" <<'STUB'
#!/bin/bash
: > "$CALLS.uv"
while [ "$#" -gt 0 ] && [ "$1" != labgrid-client ]; do printf '%s\n' "$1" >> "$CALLS.uv"; shift; done
[ "$#" -gt 0 ] || { echo "uv stand-in: no labgrid-client in the arguments" >&2; exit 97; }
shift
exec labgrid-client "$@"
STUB
cat > "$scratch/bin/ssh" <<'STUB'
#!/bin/sh
echo ssh >> "$CALLS.ssh"
exit 255
STUB
chmod +x "$scratch/bin/"*
export PATH=$scratch/bin:$PATH

fails=0
check() { # name, then the command that must succeed
    local name=$1
    shift
    if "$@"; then
        echo "ok    $name"
    else
        echo "FAIL  $name"
        echo "      ran: $*"
        for f in "$CALLS" "$CALLS.uv" "$CALLS.tty" "$CALLS.ssh" "$STDIN_SEEN"; do
            [ ! -e "$f" ] || sed "s|^|      ${f##*/}: |" "$f"
        done
        fails=$((fails + 1))
    fi
}
fresh() { rm -f "$CALLS" "$CALLS.uv" "$CALLS.tty" "$CALLS.ssh" "$STDIN_SEEN"; }

# 1. the argv, one word per argument
fresh
bash "$shipped" board-a 'uptime -p' < /dev/null > /dev/null 2>&1
argv_is() { [ "$(cat "$CALLS" 2>/dev/null)" = "$(printf '%s\n' -p board-a ssh 'uptime -p')" ]; }
check "labgrid-client runs on the named place with the command words straight after ssh" argv_is
fresh
bash "$shipped" board-b bash -s < /dev/null > /dev/null 2>&1
argv_words() { [ "$(cat "$CALLS" 2>/dev/null)" = "$(printf '%s\n' -p board-b ssh bash -s)" ]; }
check "several command words stay separate arguments" argv_words
uv_asked() { [ "$(cat "$CALLS.uv" 2>/dev/null)" = "$(printf '%s\n' run --locked --quiet --project "$(cd "$(dirname "$shipped")/.." && pwd)")" ]; }
check "uv is asked for the tree's locked labgrid-client" uv_asked
no_ssh() { [ ! -e "$CALLS.ssh" ]; }
check "the script never runs ssh itself" no_ssh

# 2. a terminal on stdin is detached before labgrid-client runs
fresh
python3 -c 'import os, subprocess, sys
master, slave = os.openpty()
subprocess.run(["bash", sys.argv[1], "board-a", "true"], stdin=slave, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)' "$shipped"
detached() { [ "$(cat "$CALLS.tty" 2>/dev/null)" = notty ] && [ ! -s "$STDIN_SEEN" ]; }
check "a terminal on stdin is replaced by /dev/null" detached

# 3. a piped stdin reaches labgrid-client
fresh
echo piped-script | bash "$shipped" board-a 'bash -s' > /dev/null 2>&1
piped() { [ "$(cat "$STDIN_SEEN" 2>/dev/null)" = piped-script ]; }
check "a piped stdin reaches labgrid-client" piped

# 4. the exit status is labgrid-client's
fresh
STATUS=7 bash "$shipped" board-a true < /dev/null > /dev/null 2>&1
rc=$?
check "labgrid-client's exit status is the script's" [ "$rc" -eq 7 ]

echo "kiosk-ssh: $fails case(s) failed"
[ "$fails" -eq 0 ]
