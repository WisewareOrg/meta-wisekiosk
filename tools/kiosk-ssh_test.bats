# Unit test for tools/kiosk-ssh.sh: the one way into a board runs a non-interactive `ssh` as root on the named board.
#
#   bats tools/kiosk-ssh_test.bats
#
# Runs the SHIPPED script (or the one named by KIOSK_SSH_UNDER_TEST) with a mock `ssh` on PATH that records its
# argv, whether its stdin is a terminal and what it read, and exits with $STATUS. The options are pinned by string; no
# real client was asked to parse them.

setup() {
  local root
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  shipped=${KIOSK_SSH_UNDER_TEST:-$root/tools/kiosk-ssh.sh}
  scratch=$BATS_TEST_TMPDIR
  mkdir -p "$scratch/bin"
  export CALLS=$scratch/calls STDIN_SEEN=$scratch/stdin

  cat >"$scratch/bin/ssh" <<'MOCK'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$CALLS"
if [ -t 0 ]; then echo tty > "$CALLS.tty"; else echo notty > "$CALLS.tty"; cat > "$STDIN_SEEN" 2>/dev/null; fi
exit "${STATUS:-0}"
MOCK
  chmod +x "$scratch/bin/"*
  export PATH=$scratch/bin:$PATH
  load ../meta-wisekiosk/recipes-core/testing/bash.sh
  use_pinned_bash "$root/mise.toml"
}

# assert_argv_ends WORD... -- the last words of the recorded argv are the given ones
assert_argv_ends() {
  [ "$(tail -n "$#" "$CALLS")" = "$(printf '%s\n' "$@")" ]
}

# 1. the argv, one word per argument
@test "ssh runs as root on the named board with the command as its last word" {
  bash "$shipped" board-a 'uptime -p' </dev/null >/dev/null 2>&1
  assert_argv_ends root@board-a 'uptime -p'
}

@test "several command words stay separate arguments" {
  bash "$shipped" board-b bash -s </dev/null >/dev/null 2>&1
  assert_argv_ends root@board-b bash -s
}

# 2. the options: never prompt, keep no host key (each slot makes its own, so a board's key changes with its image),
# give up connecting after 10 s, and drop a session whose board misses 4 keepalives 15 s apart
@test "ssh is given each connection option as -o SETTING" {
  bash "$shipped" board-a true </dev/null >/dev/null 2>&1
  local setting missing=()
  for setting in BatchMode=yes StrictHostKeyChecking=no UserKnownHostsFile=/dev/null ConnectTimeout=10 \
    ServerAliveInterval=15 ServerAliveCountMax=4; do
    [ "$(grep -xF -B1 -- "$setting" "$CALLS" | head -n1)" = -o ] || missing+=("$setting")
  done
  [ "${#missing[@]}" -eq 0 ] || {
    echo "ssh was not given -o for: ${missing[*]}"
    return 1
  }
}

# 3. a terminal on stdin is detached before ssh runs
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

# 4. a piped stdin reaches ssh
@test "a piped stdin reaches ssh" {
  echo piped-script | bash "$shipped" board-a 'bash -s' >/dev/null 2>&1
  [ "$(cat "$STDIN_SEEN")" = piped-script ]
}

# 5. the exit status is ssh's
@test "ssh's exit status is the script's" {
  run env STATUS=7 bash "$shipped" board-a true </dev/null
  [ "$status" -eq 7 ]
}

# 6. no command, or no board, is a usage error and runs no ssh
@test "a board with no command exits 2 with the usage and runs no ssh" {
  run bash "$shipped" board-a </dev/null
  [ "$status" -eq 2 ]
  [[ $output == *usage* ]]
  [ ! -e "$CALLS" ]
}

@test "no board exits non-zero with the usage and runs no ssh" {
  run bash "$shipped" </dev/null
  [ "$status" -ne 0 ]
  [[ $output == *usage* ]]
  [ ! -e "$CALLS" ]
}
