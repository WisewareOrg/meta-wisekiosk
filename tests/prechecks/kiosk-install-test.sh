#!/usr/bin/env bash
# Self-test for tools/kiosk-install.sh, from this host: an install to a place, end to end against a stand-in board.
#
#   tests/prechecks/kiosk-install-test.sh
#
# Runs the SHIPPED script (or the one named by KIOSK_INSTALL_UNDER_TEST) from a scratch checkout, as
# `tools/kiosk-install.sh <place> <bundle>`. The checkout's tools/kiosk-ssh.sh is a stand-in board, called as
# `kiosk-ssh.sh <place> <command>`: it answers the reads, blocks `rauc install` until the test releases it, and
# leaves the streaming commands sleeping. docker, curl and the reproducibility gate are stubbed. Cases are judged
# from a log of what the call reached, and from polls that are bounded; nothing is judged by elapsed time.
#
# Cases: the call ends normally; it disarms the kernel recorders once; no streaming ssh is left after it ends;
# it takes no host lock and resolves no address, because the place the bench holds serialises installs: a
# `flock`, an `ssh` and a `getent` on PATH that record their calls are never called.
#
# HOME is a scratch directory. On a failure the scratch directory is kept and named, and each failed check
# prints what it ran and the log.
#
# TO WATCH THIS FAIL, with KIOSK_INSTALL_UNDER_TEST=<a copy of the script with one seed>:
#   * end main with `exit 3`: "the call ends normally"
#   * delete `capturing=0` in stop_capture, so the cleanup disarms again: "the call disarmed its recorders once"
#   * leave out `exec` before the stream's ssh: "after the script ends none of its streaming ssh is left"
#   * add a `flock` on a lock file to the install: "the call takes no host lock"
#   * add a call that resolves the place's address (a `getent` or `ssh`): "the call resolves no address"
#
# Exit: 0 every case passed; 1 a case failed.
set -u

root=$(cd "$(dirname "$0")/../.." && pwd)
shipped=${KIOSK_INSTALL_UNDER_TEST:-$root/tools/kiosk-install.sh}
scratch=$(mktemp -d)
real_flock=$(command -v flock || true)
real_getent=$(command -v getent || true)
cleanup() {
    local rc=$? f
    jobs -p | xargs -r kill -9 2>/dev/null
    for f in "$scratch"/pg.*; do [ -e "$f" ] && kill -9 -- "-$(cat "$f")" 2>/dev/null; done
    if [ "$rc" -eq 0 ]; then
        rm -rf "$scratch"
        return
    fi
    for f in "$scratch"/out.*; do
        [ -e "$f" ] && { echo "--- ${f##*/}, exit $(cat "$scratch/rc.${f##*.}" 2>/dev/null || echo none)"; cat "$f"; }
    done
    echo "kiosk-install: scratch kept at $scratch"
}
trap cleanup EXIT
trap 'exit 143' TERM
mkdir -p "$scratch/co/tools" "$scratch/bin" "$scratch/state" "$scratch/home"
export HOME=$scratch/home LOG=$scratch/log STATE=$scratch/state RELEASE=$scratch/release BANNED=$scratch/banned
: > "$LOG"
cp "$shipped" "$scratch/co/tools/kiosk-install.sh"
printf '#!/bin/sh\nexit 0\n' > "$scratch/co/tools/reproducibility-gate.sh"
: > "$scratch/co/tools/kiosk-install-ftrace-filter.txt"
touch "$scratch/bundle.raucb"

cat > "$scratch/co/tools/kiosk-ssh.sh" <<'STUB'
#!/bin/bash
# the stand-in board: closes every descriptor it inherits above 2, as the real ssh does at start; bash's own copy
# of this script stays
self=$(readlink -f "$0")
for fd in "/proc/$$/fd/"*; do
    n=${fd##*/}
    [ "$n" -gt 2 ] && [ "$(readlink "$fd" 2>/dev/null)" != "$self" ] && eval "exec $n>&-"
done
cmd="${*: -1}"
echo "$CALL kiosk-ssh $(printf '%s' "$*" | tr '\n' ' ' | cut -c1-400)" >> "$LOG"
case "$cmd" in
    *fw_printenv*) if [ -e "$STATE/installed" ]; then printf 'BOOT_ORDER=B A\nBOOT_A_LEFT=0\nBOOT_B_LEFT=3\nBooted from: rootfs.0 (A)\n'
                   else printf 'BOOT_ORDER=A B\nBOOT_A_LEFT=3\nBOOT_B_LEFT=3\nBooted from: rootfs.0 (A)\n'; fi ;;
    *'date +%s'*) date +%s ;;
    *SSH_CLIENT*) echo local ;;
    *boot_id*) echo bootid ;;
    *'rauc install'*) for _ in $(seq 1 600); do [ -e "$RELEASE" ] && break; sleep 0.1; done; touch "$STATE/installed" ;;
    *'dmesg -w'*|*'journalctl -f'*|*'while true'*) echo $$ >> "$STATE/streams.$CALL"; exec sleep 600 ;;
    *) echo ok ;;
esac
STUB
chmod +x "$scratch/co/tools/"*.sh

# calls an install under a place must not make: each records its call, then does what the real one does
cat > "$scratch/bin/ssh" <<'STUB'
#!/bin/sh
echo "ssh $*" >> "$BANNED"
exit 255
STUB
# shellcheck disable=SC2016 # the stub expands its own arguments
printf '#!/bin/sh\necho "flock $*" >> "$BANNED"\nexec %s "$@"\n' "${real_flock:-false}" > "$scratch/bin/flock"
# shellcheck disable=SC2016 # the stub expands its own arguments
printf '#!/bin/sh\necho "getent $*" >> "$BANNED"\nexec %s "$@"\n' "${real_getent:-false}" > "$scratch/bin/getent"
cat > "$scratch/bin/docker" <<'STUB'
#!/bin/bash
echo "$CALL docker $1" >> "$LOG"
case "$1" in
    run) echo cid ;;
    port) echo "0.0.0.0:5555" ;;
    exec) cat > /dev/null ;;
    ps) ;;
esac
exit 0
STUB
printf '#!/bin/sh\nexit 0\n' > "$scratch/bin/curl"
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
        sed 's/^/      log: /' "$LOG"
        [ ! -s "$BANNED" ] || sed 's/^/      banned: /' "$BANNED"
        fails=$((fails + 1))
    fi
}
reached() { grep -q "^$1 $2" "$LOG"; }
await() {
    local _
    for _ in $(seq 1 150); do "$@" && return 0; sleep 0.1; done
    echo "FAIL  never reached: $*"
    sed 's/^/      log: /' "$LOG"
    exit 1
}
install() { # call-id place: one install in the background, in a session of its own, its output in out.<id>
    local id=$1 place=$2
    # shellcheck disable=SC2016 # the inner shell expands its own arguments
    (cd "$scratch/co" && exec setsid bash -c 'echo $$ > "$1"; env CALL="$2" tools/kiosk-install.sh "$3" "$4" > "$5" 2>&1; echo $? > "$6"' \
        _ "$scratch/pg.$id" "$id" "$place" "$scratch/bundle.raucb" "$scratch/out.$id" "$scratch/rc.$id") &
    disown
    await test -s "$scratch/pg.$id"
}
rcof() { cat "$scratch/rc.$1" 2>/dev/null; }

rm -f "$RELEASE" "$STATE/installed"
install 1 board-one
await reached 1 "docker run"
touch "$RELEASE"
await test -e "$scratch/rc.1"
check "the call ends normally" test "$(rcof 1)" = 0
disarmed_once() { [ "$(grep -c '^1 kiosk-ssh .*echo 0 > /sys/kernel/debug/pstore/record_ftrace' "$LOG")" -eq 1 ]; }
check "the call disarmed its recorders once" disarmed_once
none_alive() {
    local p
    [ -s "$STATE/streams.1" ] || return 1
    while read -r p; do
        ! kill -0 "$p" 2>/dev/null || return 1
    done < "$STATE/streams.1"
}
check "after the script ends none of its streaming ssh is left" none_alive
no_flock() { ! grep -q '^flock ' "$BANNED" 2>/dev/null; }
check "the call takes no host lock" no_flock
no_address() { ! grep -q -E '^(ssh|getent) ' "$BANNED" 2>/dev/null; }
check "the call resolves no address" no_address

echo "kiosk-install: $fails case(s) failed"
[ "$fails" -eq 0 ]
