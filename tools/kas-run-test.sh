#!/usr/bin/env bash
# Self-test for tools/kas-run.sh: the build place and the keys directory.
#
#   tools/kas-run-test.sh
#
# Runs the SHIPPED script (or the one named by KAS_RUN_UNDER_TEST) from scratch checkouts, with
# HOME in a scratch directory, a stub `kas-container` first on PATH that records when it begins
# and ends and sleeps, and a stub `uv` that runs a stub `labgrid-client`: a small file-backed
# coordinator with one place, `build`, a reservation queue ordered by priority then age, and the
# reserve, wait, acquire, release and cancel-reservation commands. The real build-input writers are
# replaced by stubs; nothing touches the host's hashserv directory, Docker or a real build. The last
# case runs the script through the real `uv run labgrid-client` against a real `labgrid-coordinator` on a
# scratch port, and fails the run if that coordinator does not start.
#
# Cases are judged by the order of begin and end lines in one log, never by elapsed time. They are:
# two builds never overlap and a build says it is taking the build place; a build reserves `build` with
# BENCH_PRIORITY, 0 when unset, and a higher priority runs before a lower one that asked earlier;
# a build killed with its process group releases the place and cancels its reservation; the exit
# status is kas-container's and the place is released and the reservation cancelled whatever it
# is; only `shell` with at most one more argument does not reserve, and `shell f -c x`,
# `shell f --command=x` and `shell f -kc x` do; an unreachable coordinator stops the call before the
# container, with the script's own message; a caller with BENCH_HOLDS_BUILD=1 reserves nothing and
# builds beside a holder; a refused call does not wait; two waiters both wait and both run after the
# holder; a waiter interrupted while it waits never builds and leaves no
# reservation; a keyed call makes local/keys as the caller, with the mount still read-only, and an
# unkeyed call makes nothing; a failed mkdir of local/keys stops before the container and names the path.
#
# On a failure the scratch directory is kept and named, each failed check prints what it ran and the log,
# and every call's output is printed.
#
# TO WATCH THIS FAIL -- before trusting a green run, run it against a scratch copy of the script,
# one seed each, with KAS_RUN_UNDER_TEST=<copy>:
#   * delete the `lg wait` line: "builds never overlap" and "two waiters both wait and both run after the holder"
#   * drop "taking the build place" from the message: "a build says it is taking the build place"
#   * replace `--prio "${BENCH_PRIORITY:-0}"` with `--prio 0`: "the reservation carries BENCH_PRIORITY"
#   * delete the `lg cancel-reservation` line in cleanup: the run stops at "never saw 'begin A'" (the place stays allocated)
#   * delete the `lg -p build release` line in cleanup: the run stops at "never saw 'begin A'" (the place stays acquired)
#   * replace the final `"${cmd[@]}"` with `exec "${cmd[@]}"`: the run hangs at its first second build (the place is never released)
#   * replace the reserve's `|| { echo …; exit 1; }` with `|| true`: "an unreachable coordinator stops the call …"
#   * read the shell case as `shell` with none of -c, --cmd or --command: "shell <config> --command=bitbake x reserves"
#   * drop the `BENCH_HOLDS_BUILD` test from the reserve block's condition: "BENCH_HOLDS_BUILD=1 builds without reserving or acquiring"
#   * add `|| true` to the `lg -p build acquire` line: "a failing acquire cancels the reservation, releases the place it may hold and builds nothing"
#   * delete the `stop "kas-run-$$"` line in cleanup: "SIGTERM to the script alone stops the container by its name …"
#   * drop ` --name kas-run-$$` from the runtime args: the same case
#   * drop the `|| true` after the engine stop: "a failing engine stop changes neither the exit status nor the release"
#   * add the name for every caller (`if true`): "a caller that does not hold the place names no container …"
#   * send `lg wait` to `>&2`: "a waiting build's output does not carry the coordinator's poll lines"
#   * delete the `lg -p build acquire` line: "the real coordinator shows the place acquired while the build runs"
#   * read `uv run --frozen` for `--locked`: the run stops at "never saw 'begin A'" (the uv stub takes only the shipped form)
#   * make the reserve block run for every verb: "interactive shell does not wait"
#   * move the reserve block above the --runtime-args refusal: "a refusal does not wait"
#   * delete `mkdir -p local/keys`: "a keyed call makes local/keys"
#   * move that mkdir out of the PIPELINE_KEYS_DIR block: "a call without PIPELINE_KEYS_DIR makes no local/"
#   * drop `:ro` from the keys mount: "the keys mount stays read-only"
#   * replace the mkdir's error with `|| true`: "a failed mkdir of local/keys stops before the container"
#
# Exit: 0 every case passed; 1 a case failed, the script or stub never started, or it was run as root,
# where the unwritable directory case 11 makes does not deny a write.
set -u

if [ "$(id -u)" -eq 0 ]; then
    echo "kas-run-test: cannot seed an unwritable directory as root (case 11); run it as a normal user"
    exit 1
fi

root=$(cd "$(dirname "$0")/.." && pwd)
shipped=${KAS_RUN_UNDER_TEST:-$root/tools/kas-run.sh}
scratch=$(mktemp -d)
finish() {
    local rc=$? f
    jobs -p | xargs -r kill 2>/dev/null
    pkill -f "$scratch/bin/" 2>/dev/null
    [ -z "${coordinator:-}" ] || kill "$coordinator" 2>/dev/null
    if [ "$rc" -eq 0 ]; then
        rm -rf "$scratch"
        return
    fi
    for f in "$scratch"/*.out; do
        [ -s "$f" ] && { echo "--- $f"; cat "$f"; }
    done
    echo "kas-run-test: scratch kept at $scratch"
}
trap finish EXIT

real_uv=$(asdf which uv 2>/dev/null || command -v uv)
export UV_CACHE_DIR=${UV_CACHE_DIR:-$("$real_uv" cache dir)}
unset PIPELINE_KEYS_DIR KAS_RUN_TMP_DIR KAS_RUN_ENV BENCH_PRIORITY BENCH_HOLDS_BUILD COORD_DOWN COORD_FAIL ENGINE_FAIL KAS_CONTAINER_ENGINE
export HOME=$scratch/home
hs=$HOME/.local/share/bitbake-hashserv
mkdir -p "$hs" "$scratch/bin"
log=$scratch/log
export LOG=$log
export COORD=$scratch/coord
export LG_LOG=$scratch/lg.log
mkdir -p "$COORD/queue"

cat > "$scratch/bin/kas-container" <<'STUB'
#!/bin/sh
# sh around a stand-in container, as the real kas-container is sh around docker: the container is a
# child that outlives a signal to this script and ends only when the stub engine stops it
echo "begin ${TAG:-?}" >> "$LOG"
echo "local=$([ -d local ] && echo yes || echo no) keys_owner=$(stat -c %u local/keys 2>/dev/null || echo none)" >> "$LOG.local"
echo "$*" >> "$LOG.args"
(
    # held until the test releases it, or for HOLD seconds
    if [ -n "${RELEASE:-}" ]; then
        for _ in $(seq 1 600); do [ -e "$RELEASE" ] && break; sleep 0.1; done
    else
        sleep "${HOLD:-0}"
    fi
    echo "end ${TAG:-?}" >> "$LOG"
    exit "${EXITS:-0}"
) &
container=$!
echo "$container" > "$LOG.container"
name=$(echo "$*" | sed -n 's/.*--name \([^ ]*\).*/\1/p')
[ -z "$name" ] || echo "$container" > "$COORD/container-$name"
wait "$container"
exit $?
STUB

# `docker stop NAME` ends the stand-in container of that name, as the engine does
cat > "$scratch/bin/docker" <<'STUB'
#!/bin/bash
echo "$*" >> "$LOG.engine"
[ -z "${ENGINE_FAIL:-}" ] || { echo "docker: stop failed" >&2; exit 1; }
[ "$1" = stop ] && [ -f "$COORD/container-$2" ] && kill "$(cat "$COORD/container-$2")" 2>/dev/null
exit 0
STUB

# `uv run … labgrid-client ARGS` runs the stub coordinator client below
cat > "$scratch/bin/uv" <<'STUB'
#!/bin/bash
[ "$1 $2 $3 $4" = "run --locked --quiet labgrid-client" ] || { echo "uv stub: unexpected arguments: $*" >&2; exit 2; }
shift 4
exec "$(dirname "$0")/labgrid-client" "$@"
STUB

# One place, `build`: reservations queue by priority then age; the place is allocated to one at a time
# until its reservation is cancelled, as labgrid's coordinator does.
cat > "$scratch/bin/labgrid-client" <<'STUB'
#!/bin/bash
echo "$*" >> "$LG_LOG"
[ "${1:-}" = -p ] && shift 2
cmd=$1
shift
[ "$cmd" != "${COORD_FAIL:-}" ] || { echo "labgrid-client: $cmd failed" >&2; exit 1; }
case $cmd in
reserve)
    [ -z "${COORD_DOWN:-}" ] || { echo "labgrid-client: coordinator unreachable" >&2; exit 1; }
    while [ "$1" != --prio ]; do
        [ $# -gt 0 ] || { echo "labgrid-client: reserve without --prio" >&2; exit 2; }
        shift
    done
    token="$(date +%s%N)-$$"
    echo "$2 $token" > "$COORD/queue/$token"
    echo "export LG_TOKEN=$token"
    ;;
wait)
    for _ in $(seq 1 600); do
        [ -e "$COORD/queue/$1" ] || { echo "Reservation $1 does not exist" >&2; exit 1; }
        [ "$(cat "$COORD/alloc/token" 2>/dev/null)" = "$1" ] && exit 0
        echo "state: waiting"
        best=$(cat "$COORD"/queue/* 2>/dev/null | sort -k1,1nr -k2,2 | head -1 | cut -d' ' -f2)
        if [ "$best" = "$1" ] && mkdir "$COORD/alloc" 2>/dev/null; then
            echo "$1" > "$COORD/alloc/token"
            exit 0
        fi
        sleep 0.1
    done
    exit 1
    ;;
cancel-reservation)
    [ -e "$COORD/queue/$1" ] || exit 1
    rm -f "$COORD/queue/$1"
    [ "$(cat "$COORD/alloc/token" 2>/dev/null)" = "$1" ] && rm -rf "$COORD/alloc"
    exit 0
    ;;
acquire) ;;
release)
    kill -0 "$(cat "$LOG.container" 2>/dev/null)" 2>/dev/null && echo "released while the container ran" >> "$LOG.alive"
    ;;
*)
    echo "labgrid-client: unexpected command $cmd" >&2
    exit 2
    ;;
esac
STUB
chmod +x "$scratch/bin/kas-container" "$scratch/bin/docker" "$scratch/bin/uv" "$scratch/bin/labgrid-client"
export PATH=$scratch/bin:$PATH

for c in one two; do
    mkdir -p "$scratch/$c/tools"
    cp "$shipped" "$scratch/$c/tools/kas-run.sh"
    printf '#!/bin/sh\nexit 0\n' > "$scratch/$c/tools/write-build-rev.sh"
    : > "$scratch/$c/tools/go-mods.py"
    : > "$scratch/$c/tools/app-lockfile.py"
    chmod +x "$scratch/$c/tools/"*.sh
done

fails=0
check() { # name, then the command that must succeed
    local name=$1
    shift
    if "$@"; then
        echo "ok    $name"
    else
        echo "FAIL  $name"
        echo "      ran: $*"
        sed 's/^/      log: /' "$log"
        sed 's/^/      lg: /' "$LG_LOG"
        fails=$((fails + 1))
    fi
}
not() { # the command must fail
    ! "$@"
}
log_is() { # the log holds exactly these words, in order
    [ "$(tr '\n' ' ' < "$log")" = "$*" ]
}
has() { # a line is in the log
    grep -qx "$1" "$log"
}
before() { # line $1 comes before line $2 in the log
    local a b
    a=$(grep -n -x -m1 "$1" "$log" | cut -d: -f1)
    b=$(grep -n -x -m1 "$2" "$log" | cut -d: -f1)
    [ -n "$a" ] && [ -n "$b" ] && [ "$a" -lt "$b" ]
}
await() { # a line in the log, or a failure of the whole test if it never comes
    local _
    for _ in $(seq 1 150); do
        has "$1" && return 0
        sleep 0.1
    done
    echo "FAIL  never saw '$1' in the log: the script did not start or the stub did not run"
    exit 1
}
await_waiting() { # the output file $1 says its build is waiting for the place
    local _
    for _ in $(seq 1 100); do grep -q "taking the build place" "$1" 2>/dev/null && return 0; sleep 0.1; done
    return 1
}
no_waiter_left() { # no stub `wait` of this run is still polling
    local _
    for _ in $(seq 1 30); do
        pgrep -f "$scratch/bin/labgrid-client wait" > /dev/null || return 0
        sleep 0.1
    done
    return 1
}
coord_idle() { # no reservation and no allocation left behind
    [ -z "$(ls "$COORD/queue")" ] && [ ! -e "$COORD/alloc" ]
}
release="$scratch/release"
hold() { # start a build in checkout one that holds the place until $release exists
    rm -f "$release"
    (cd "$scratch/one" && RELEASE="$release" TAG=A tools/kas-run.sh build a.yaml > "$scratch/hold.out" 2>&1) &
    await "begin A"
}
let_go() { # release the holder and wait for everything started
    touch "$release"
    wait
}

# 1. two builds never overlap, a build says it is taking the build place, and nothing is left behind
: > "$log"
rm -f "$release"
(cd "$scratch/one" && RELEASE="$release" TAG=A tools/kas-run.sh build a.yaml > "$scratch/a.out" 2>&1) &
await "begin A"
(cd "$scratch/two" && TAG=B tools/kas-run.sh build b.yaml > "$scratch/b.out" 2>&1) &
await_waiting "$scratch/b.out"
let_go
check "builds never overlap" log_is "begin A end A begin B end B "
check "a build says it is taking the build place" grep -q "taking the build place" "$scratch/b.out"
check "a waiting build's output does not carry the coordinator's poll lines" not grep -q "state: waiting" "$scratch/b.out"
check "the place and the queue are empty after two builds" coord_idle

# 2. a killed holder, its own process group killed whole, releases the place and cancels its reservation
: > "$log"
: > "$LG_LOG"
rm -f "$release"
(cd "$scratch/one" && RELEASE="$release" TAG=A exec setsid tools/kas-run.sh build a.yaml > "$scratch/2a.out" 2>&1) &
holder=$!
await "begin A"
(cd "$scratch/two" && TAG=B timeout 15 tools/kas-run.sh build b.yaml > "$scratch/2b.out" 2>&1) &
await_waiting "$scratch/2b.out"
kill -TERM -- "-$holder" 2>/dev/null || kill -TERM "$holder"
wait 2>/dev/null
killed_holder_cleans_up() {
    has "end B" && not has "end A" && grep -qx -- "-p build release" "$LG_LOG" && coord_idle
}
check "a killed holder releases and cancels, and the waiter then builds" killed_holder_cleans_up

# 3. the exit status is kas-container's, and a failed build releases the place and cancels its reservation
: > "$LG_LOG"
(cd "$scratch/one" && EXITS=7 tools/kas-run.sh build a.yaml > "$scratch/3.out" 2>&1)
status=$?
check "the exit status is kas-container's" test "$status" -eq 7
failed_build_cleans_up() { grep -qx -- "-p build release" "$LG_LOG" && grep -q '^cancel-reservation ' "$LG_LOG" && coord_idle; }
check "a failed build releases and cancels" failed_build_cleans_up

# 4. an interactive shell does not reserve; shell given a command, in any spelling, does
: > "$log"
: > "$LG_LOG"
hold
: > "$LG_LOG"
(cd "$scratch/two" && TAG=S tools/kas-run.sh shell s.yaml > "$scratch/4.out" 2>&1)
ran_beside_holder() { has "end S" && not has "end A" && [ ! -s "$LG_LOG" ]; }
check "interactive shell does not wait" ran_beside_holder
let_go
shell_waits() { # the shell call with these arguments waits for the holder
    : > "$log"
    hold
    (cd "$scratch/two" && TAG=C timeout 30 tools/kas-run.sh shell s.yaml "$@" > "$scratch/c.out" 2>&1) &
    await_waiting "$scratch/c.out"
    ! has "begin C"
    held=$?
    let_go
    [ "$held" -eq 0 ] && before "end A" "begin C"
}
for words in "-c|bitbake x" "--command=bitbake x" "-kc|bitbake x"; do
    IFS='|' read -r -a args <<< "$words"
    check "shell <config> ${args[0]} reserves" shell_waits "${args[@]}"
done

# 5. an unreachable coordinator stops the call before the container, with the script's own message
: > "$log"
(cd "$scratch/one" && COORD_DOWN=1 TAG=L tools/kas-run.sh build a.yaml > "$scratch/5.out" 2>&1)
rc=$?
stops_naming_the_place() {
    [ "$rc" -eq 1 ] && grep -qF "tools/kas-run.sh: cannot reserve the build place" "$scratch/5.out" && not has "begin L"
}
check "an unreachable coordinator stops the call before the container, and the script's message says so" \
    stops_naming_the_place

# 6. a refused call does not wait for the place
: > "$log"
hold
: > "$LG_LOG"
(cd "$scratch/two" && tools/kas-run.sh build x.yaml --runtime-args y > "$scratch/6.out" 2>&1)
rc=$?
! has "end A"
refused_early=$?
no_coordinator_call=1
[ -s "$LG_LOG" ] || no_coordinator_call=0
let_go
refused_at_once() { [ "$rc" -eq 2 ] && [ "$refused_early" -eq 0 ] && [ "$no_coordinator_call" -eq 0 ]; }
check "a refusal does not wait" refused_at_once

# 7. the waiter's exit status is kas-container's too
: > "$log"
hold
(cd "$scratch/two" && EXITS=9 TAG=B timeout 30 tools/kas-run.sh build b.yaml > "$scratch/7.out" 2>&1; echo "$?" > "$scratch/rc7") &
sleep 1
let_go
check "the waiter's exit status is kas-container's" test "$(cat "$scratch/rc7")" -eq 9

# 8. two waiters both wait, and both run after the holder
: > "$log"
mkdir -p "$scratch/three/tools"
cp "$scratch/two/tools/"* "$scratch/three/tools/"
hold
(cd "$scratch/two" && HOLD=1 TAG=B timeout 30 tools/kas-run.sh build b.yaml > "$scratch/w2.out" 2>&1) &
(cd "$scratch/three" && HOLD=1 TAG=C timeout 30 tools/kas-run.sh build c.yaml > "$scratch/w3.out" 2>&1) &
await_waiting "$scratch/w2.out"
await_waiting "$scratch/w3.out"
let_go
both_wait_and_run() {
    log_is "begin A end A begin B end B begin C end C " || log_is "begin A end A begin C end C begin B end B "
}
check "two waiters both wait and both run after the holder" both_wait_and_run

# 9. a waiter interrupted while it waits never runs kas-container and leaves no reservation (TERM: a
# caller without job control ignores INT)
: > "$log"
hold
(cd "$scratch/two" && TAG=B exec tools/kas-run.sh build b.yaml > "$scratch/9.out" 2>&1) &
waiter=$!
await_waiting "$scratch/9.out"
was_waiting=$?
kill -TERM "$waiter" 2>/dev/null
for _ in $(seq 1 50); do kill -0 "$waiter" 2>/dev/null || break; sleep 0.1; done
only_the_holder_queued() { [ "$(find "$COORD/queue" -type f | wc -l)" -eq 1 ]; }
check "an interrupted waiter's reservation is cancelled" only_the_holder_queued
let_go
interrupted_never_built() { [ "$was_waiting" -eq 0 ] && not has "begin B"; }
check "a waiter interrupted while it waits never builds" interrupted_never_built
check "no stub waiter outlives its case" no_waiter_left

# 10. a keyed call makes local/keys, as the caller, before the container starts, and the keys mount stays
# read-only; a call without PIPELINE_KEYS_DIR makes nothing
for c in four five; do
    mkdir -p "$scratch/$c/tools"
    cp "$scratch/two/tools/"* "$scratch/$c/tools/"
done
mkdir -p "$scratch/keys-src"
rm -f "$log.local" "$log.args"
(cd "$scratch/four" && PIPELINE_KEYS_DIR="$scratch/keys-src" tools/kas-run.sh build k.yaml > "$scratch/10k.out" 2>&1)
check "a keyed call makes local/keys as the caller before the container starts" \
    grep -qx "local=yes keys_owner=$(id -u)" "$log.local"
check "the keys mount stays read-only" grep -q -- "-v $scratch/keys-src:/work/local/keys:ro" "$log.args"
rm -f "$log.local"
(cd "$scratch/five" && tools/kas-run.sh build n.yaml > "$scratch/10n.out" 2>&1)
check "a call without PIPELINE_KEYS_DIR makes no local/" grep -qx "local=no keys_owner=none" "$log.local"

# 11. a failed mkdir of local/keys stops before the container starts, the error names the path, and the
# place is released
mkdir -p "$scratch/six/tools" "$scratch/six/local"
cp "$scratch/two/tools/"* "$scratch/six/tools/"
chmod 555 "$scratch/six/local"
rm -f "$log.local"
out=$(cd "$scratch/six" && PIPELINE_KEYS_DIR="$scratch/keys-src" tools/kas-run.sh build k.yaml 2>&1)
rc=$?
chmod 755 "$scratch/six/local"
stopped_early() { [ "$rc" -ne 0 ] && [ ! -e "$log.local" ] && printf '%s' "$out" | grep -q "$scratch/six/local/keys" && coord_idle; }
check "a failed mkdir of local/keys stops before the container, names the path and frees the place" stopped_early

# 12. a build reserves with BENCH_PRIORITY, 0 when unset, and a higher priority runs before a lower one
# that asked earlier
: > "$log"
: > "$LG_LOG"
hold
(cd "$scratch/two" && BENCH_PRIORITY=-1 TAG=B timeout 30 tools/kas-run.sh build b.yaml > "$scratch/12b.out" 2>&1) &
await_waiting "$scratch/12b.out"
(cd "$scratch/three" && TAG=C timeout 30 tools/kas-run.sh build c.yaml > "$scratch/12c.out" 2>&1) &
await_waiting "$scratch/12c.out"
let_go
check "the reservation carries BENCH_PRIORITY" grep -qx "reserve --shell --prio -1 name=build" "$LG_LOG"
check "the reservation's priority is 0 when BENCH_PRIORITY is unset" grep -qx "reserve --shell --prio 0 name=build" "$LG_LOG"
check "a higher priority runs before a lower one that asked earlier" log_is "begin A end A begin C end C begin B end B "

check "no stub waiter outlives the run" no_waiter_left

# 13. a caller that already holds the place (BENCH_HOLDS_BUILD=1) neither reserves nor acquires, and runs
# beside a holder
: > "$log"
hold
: > "$LG_LOG"
(cd "$scratch/two" && BENCH_HOLDS_BUILD=1 TAG=H tools/kas-run.sh build h.yaml > "$scratch/13.out" 2>&1)
ran_beside_holder_without_coordinator() { has "end H" && not has "end A" && [ ! -s "$LG_LOG" ]; }
check "BENCH_HOLDS_BUILD=1 builds without reserving or acquiring" ran_beside_holder_without_coordinator
let_go

# 14. a failing coordinator command ends the call without a build when it fails before the build, with the
# reservation cancelled and the place released only if it was acquired; a failing release or cancel is
# reported and does not change the build's status
lg_calls() { grep -c "$1" "$LG_LOG"; }
fails_before_building() { # the command $1 fails: nonzero, no build, a cancel, and $2 releases
    : > "$log"
    : > "$LG_LOG"
    (cd "$scratch/one" && COORD_FAIL=$1 TAG=F tools/kas-run.sh build f.yaml > "$scratch/14.out" 2>&1)
    local rc=$?
    [ "$rc" -ne 0 ] && not has "begin F" && [ "$(lg_calls '^cancel-reservation ')" -eq 1 ] \
        && [ "$(lg_calls '^-p build release')" -eq "$2" ] && coord_idle
}
check "a failing wait cancels the reservation and builds nothing" fails_before_building wait 0
check "a failing acquire cancels the reservation, releases the place it may hold and builds nothing" fails_before_building acquire 1
reported_and_status_kept() { # the command $1 fails after a build that exits 5: reported, status 5
    : > "$log"
    (cd "$scratch/one" && COORD_FAIL=$1 EXITS=5 TAG=F tools/kas-run.sh build f.yaml > "$scratch/14.out" 2>&1)
    local rc=$?
    [ "$rc" -eq 5 ] && grep -qF "tools/kas-run.sh: cannot $2" "$scratch/14.out"
}
check "a failing release is reported and the build's status kept" reported_and_status_kept release "release the build place"
check "a failing cancel is reported and the build's status kept" reported_and_status_kept cancel-reservation "cancel reservation"
rm -rf "$COORD/alloc" "$COORD/queue"/*

# 15. SIGTERM to the script alone stops the container through the engine, by the name the script gave it,
# and the place is released only after the container has ended; a caller that does not hold the place
# names no container and stops nothing; a failing stop changes neither the exit status nor the release
: > "$log"
: > "$LG_LOG"
rm -f "$release" "$log.engine" "$log.alive" "$log.args" "$COORD"/container-*
(cd "$scratch/one" && RELEASE="$release" TAG=T exec tools/kas-run.sh build t.yaml > "$scratch/16.out" 2>&1) &
termed=$!
await "begin T"
for _ in $(seq 1 100); do compgen -G "$COORD/container-*" > /dev/null && break; sleep 0.1; done
kill -TERM "$termed"
wait "$termed" 2>/dev/null
sleep 1
cname=$(sed -n 's/.*--name \([^ ]*\).*/\1/p' "$log.args")
termed_script_stops_the_container() {
    [ -n "$cname" ] && grep -qx "stop $cname" "$log.engine" && not has "end T" && [ ! -e "$log.alive" ] \
        && grep -qx -- "-p build release" "$LG_LOG" && coord_idle
}
check "SIGTERM to the script alone stops the container by its name, then releases the place" termed_script_stops_the_container
rm -f "$release" "$log.engine" "$log.args"
(cd "$scratch/one" && BENCH_HOLDS_BUILD=1 tools/kas-run.sh build n.yaml > "$scratch/16n.out" 2>&1)
(cd "$scratch/one" && tools/kas-run.sh shell s.yaml > "$scratch/16s.out" 2>&1)
check "a caller that does not hold the place names no container and stops nothing" \
    not grep -q -e "--name" "$log.args"
check "a caller that does not hold the place runs no engine stop" test ! -e "$log.engine"
: > "$LG_LOG"
(cd "$scratch/one" && ENGINE_FAIL=1 EXITS=5 TAG=T tools/kas-run.sh build t.yaml > "$scratch/16f.out" 2>&1)
rc=$?
check "a failing engine stop changes neither the exit status nor the release" \
    test "$rc" -eq 5 -a "$(grep -cx -- '-p build release' "$LG_LOG")" -eq 1

# 16. the shipped script against labgrid itself: the real `uv run --locked labgrid-client` and a real
# `labgrid-coordinator` on a scratch port, with only kas-container stubbed. The coordinator not starting
# fails the run.
port=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
export LG_COORDINATOR=127.0.0.1:$port
export UV_PROJECT_ENVIRONMENT=$root/.venv
mkdir -p "$scratch/real/tools" "$scratch/realbin" "$scratch/coordinator-state"
cp "$scratch/two/tools/"* "$scratch/real/tools/"
cp "$root/pyproject.toml" "$root/uv.lock" "$scratch/real/"
ln -s "$real_uv" "$scratch/realbin/uv"
(cd "$scratch/coordinator-state" && exec "$real_uv" run --project "$scratch/real" --locked --quiet labgrid-coordinator \
    -l "$LG_COORDINATOR" > "$scratch/coordinator.out" 2>&1) &
coordinator=$!
lgc() { (cd "$scratch/real" && PATH="$scratch/realbin:$PATH" uv run --locked --quiet labgrid-client "$@"); }
for _ in $(seq 1 200); do lgc places > /dev/null 2>&1 && break; sleep 0.1; done
if ! lgc places > /dev/null 2>&1; then
    echo "FAIL  the labgrid coordinator did not start on $LG_COORDINATOR"
    sed 's/^/      coordinator: /' "$scratch/coordinator.out"
    exit 1
fi
lgc -p build create > /dev/null
: > "$log"
rm -f "$release"
(cd "$scratch/real" && PATH="$scratch/realbin:$PATH" RELEASE="$release" TAG=R tools/kas-run.sh build r.yaml > "$scratch/15.out" 2>&1) &
await "begin R"
real_place_acquired() { lgc -p build show | grep -E "^ *acquired: " | grep -qv "None"; }
check "the real coordinator shows the place acquired while the build runs" real_place_acquired
touch "$release"
wait "$!" 2>/dev/null
for _ in $(seq 1 100); do has "end R" && break; sleep 0.1; done
real_place_clean() {
    has "end R" && lgc -p build show | grep -qE "^ *acquired: None" && [ -z "$(lgc reservations)" ]
}
check "the real coordinator shows the place released and no reservation after the build" real_place_clean
kill "$coordinator" 2>/dev/null

echo "kas-run: $fails case(s) failed"
[ "$fails" -eq 0 ]
