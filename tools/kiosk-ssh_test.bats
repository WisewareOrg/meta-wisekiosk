# Unit test for tools/kiosk-ssh.sh: the one way into a board runs `labgrid-client` on the named place.
#
#   bats tools/kiosk-ssh_test.bats
#
# Runs the SHIPPED script (or the one named by KIOSK_SSH_UNDER_TEST) with a mock `labgrid-client` that
# records its argv, whether its stdin is a terminal and what it read, and exits with $STATUS. A mock `uv`
# on PATH records the words before `labgrid-client`, the launcher's own flags, and hands the rest to the
# mock. A mock `ssh` on PATH records any call and fails: the script must not reach for ssh itself.
#
# Cases: the launcher runs the tree's pinned `labgrid-client` (`run --locked --quiet --project <tree>`); the
# argv is `-p <place> ssh <command words>`, one word per argument and no `--` of its own, as labgrid's driver
# adds one; a terminal on stdin is replaced by /dev/null before labgrid-client runs; a piped stdin reaches it;
# its exit status is the script's.

setup() {
  local root
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  shipped=${KIOSK_SSH_UNDER_TEST:-$root/tools/kiosk-ssh.sh}
  scratch=$BATS_TEST_TMPDIR
  mkdir -p "$scratch/bin"
  export CALLS=$scratch/calls STDIN_SEEN=$scratch/stdin

  cat >"$scratch/bin/labgrid-client" <<'MOCK'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$CALLS"
if [ -t 0 ]; then echo tty > "$CALLS.tty"; else echo notty > "$CALLS.tty"; cat > "$STDIN_SEEN" 2>/dev/null; fi
exit "${STATUS:-0}"
MOCK
  cat >"$scratch/bin/uv" <<'MOCK'
#!/usr/bin/env bash
: > "$CALLS.uv"
while [ "$#" -gt 0 ] && [ "$1" != labgrid-client ]; do printf '%s\n' "$1" >> "$CALLS.uv"; shift; done
[ "$#" -gt 0 ] || { echo "uv mock: no labgrid-client in the arguments" >&2; exit 97; }
shift
exec labgrid-client "$@"
MOCK
  cat >"$scratch/bin/ssh" <<'MOCK'
#!/bin/sh
echo ssh >> "$CALLS.ssh"
exit 255
MOCK
  chmod +x "$scratch/bin/"*
  export PATH=$scratch/bin:$PATH
}

# 1. the argv, one word per argument
@test "labgrid-client runs on the named place with the command words straight after ssh" {
  bash "$shipped" board-a 'uptime -p' </dev/null >/dev/null 2>&1
  [ "$(cat "$CALLS")" = "$(printf '%s\n' -p board-a ssh 'uptime -p')" ]
}

@test "several command words stay separate arguments" {
  bash "$shipped" board-b bash -s </dev/null >/dev/null 2>&1
  [ "$(cat "$CALLS")" = "$(printf '%s\n' -p board-b ssh bash -s)" ]
}

@test "uv is asked for the tree's locked labgrid-client" {
  local tree
  bash "$shipped" board-a true </dev/null >/dev/null 2>&1
  tree=$(cd "$(dirname "$shipped")/.." && pwd)
  [ "$(cat "$CALLS.uv")" = "$(printf '%s\n' run --locked --quiet --project "$tree")" ]
}

@test "the script never runs ssh itself" {
  bash "$shipped" board-a true </dev/null >/dev/null 2>&1
  [ ! -e "$CALLS.ssh" ]
}

# 2. a terminal on stdin is detached before labgrid-client runs
@test "a terminal on stdin is replaced by /dev/null" {
  python3 -c 'import os, subprocess, sys
master, slave = os.openpty()
subprocess.run(
    ["bash", sys.argv[1], "board-a", "true"],
    stdin=slave, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
)' "$shipped"
  [ "$(cat "$CALLS.tty")" = notty ]
  [ ! -s "$STDIN_SEEN" ]
}

# 3. a piped stdin reaches labgrid-client
@test "a piped stdin reaches labgrid-client" {
  echo piped-script | bash "$shipped" board-a 'bash -s' >/dev/null 2>&1
  [ "$(cat "$STDIN_SEEN")" = piped-script ]
}

# 4. the exit status is labgrid-client's
@test "labgrid-client's exit status is the script's" {
  run env STATUS=7 bash "$shipped" board-a true </dev/null
  [ "$status" -eq 7 ]
}
