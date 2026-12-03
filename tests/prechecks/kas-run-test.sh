#!/usr/bin/env bash
# Self-test for tools/kas-run.sh: the build place and the keys directory.
#
#   tests/prechecks/kas-run-test.sh
#
# Runs the SHIPPED script (or the one named by KAS_RUN_UNDER_TEST) from scratch checkouts against a real
# `labgrid-coordinator` on a scratch port, started once at the top with the place `build`, through the real
# `uv run --locked labgrid-client`; the run fails if the coordinator does not start. Stubbed are only what
# is not labgrid: `kas-container`, which records when it begins and ends and sleeps; `docker`; the
# build-input writers; and a `uv` on PATH that insists on the shipped argument form, logs the labgrid-client
# call, can fail one named command, and execs the real `uv`. HOME is a scratch directory; nothing touches
# the host's hashserv directory, Docker or a real build.
#
# Cases are judged by the order of begin and end lines in one log, never by elapsed time, and by the
# coordinator's own state afterwards: no reservation and the place not acquired. They are: two builds
# never overlap and a build says it is taking the build place; a build killed with its process group
# releases the place and cancels its reservation; the exit status is kas-container's and the place is
# released and the reservation cancelled whatever it is; only `shell` with at most one more argument does
# not reserve, and `shell f -c x`, `shell f --command=x` and `shell f -kc x` do; a coordinator nothing
# listens on stops the call before the container, with the script's own message; a caller with
# BENCH_HOLDS_BUILD=1 reserves nothing and builds beside a holder; a refused call does not wait; two
# waiters both wait and both run after the holder; a waiter interrupted while it waits never builds and
# leaves no reservation; a keyed call makes local/keys as the caller, with the mount still read-only, and
# an unkeyed call makes nothing; a failed mkdir of local/keys stops before the container and names the
# path; reservations carry BENCH_PRIORITY, 0 when unset; a coordinator
# command that fails ends the call cleanly; SIGTERM to the script alone stops the container by name before
# the place is released; the place is acquired while the build runs and clean afterwards; place_of_host maps a resolved host
# to the one place whose NetworkService has its address, and refuses an unresolved host, an address no
# NetworkService has and an ambiguous match, each with no reservation left (a real `labgrid-exporter` on
# the scratch coordinator exports the NetworkService).
#
# On a failure the scratch directory is kept and named, each failed check prints what it ran and the log,
# and every call's output is printed.
#
# TO WATCH THIS FAIL -- before trusting a green run, run it against a scratch copy of the script,
# one seed each, with KAS_RUN_UNDER_TEST=<copy>; the copy sits beside a copy of tools/place-lock.sh,
# and the seeds marked (helper) are made in that copy:
#   * (helper) delete the `_place_lg wait` line: "builds never overlap …"
#   * (helper) drop "taking the $2 place" from the message: "a build says it is taking the build place"
#   * (helper) replace `--prio "${BENCH_PRIORITY:-0}"` with `--prio 0`: "the reservation carries BENCH_PRIORITY"
#   * (helper) delete the `_place_lg cancel-reservation` line in place_unlock: the run stops at "never saw 'begin A'" (the place stays allocated)
#   * (helper) delete the `_place_lg -p "$_place_of" release` line in place_unlock: the same (the place stays acquired)
#   * replace the background `"${cmd[@]}" <&0 &` with `exec "${cmd[@]}"`: "builds never overlap …"
#   * (helper) replace the reserve's `|| { echo …; exit 1; }` with `|| true`: "an unreachable coordinator stops the call …"
#   * read the shell case as `shell` with none of -c, --cmd or --command: "shell <config> --command=bitbake x reserves"
#   * drop the `BENCH_HOLDS_BUILD` test from the reserve block's condition: "BENCH_HOLDS_BUILD=1 builds without reserving or acquiring"
#   * (helper) add `|| true` to the `_place_lg -p "$2" acquire` line: "a failing acquire cancels the reservation, releases the place it may hold and builds nothing"
#   * delete the `stop "kas-run-$$"` line in cleanup: "SIGTERM to the script alone stops the container by its name …"
#   * drop ` --name kas-run-$$` from the runtime args: the same case
#   * drop the `|| true` after the engine stop: "a failing engine stop changes neither the exit status nor the release"
#   * add the name for every caller (`if true`): "a caller that does not hold the place names no container …"
#   * (helper) send `_place_lg wait` to `>&2`: "a waiting build's output does not carry the coordinator's poll lines"
#   * (helper) delete the `_place_lg -p "$2" acquire` line: "shell <config> -c reserves" and "the place is acquired while the build runs"
#   * (helper) read `$resolved` for `$addr` in the awk's `want`: "place_of_host maps a resolved host to its place"
#   * (helper) delete the `[ -z "$rpath" ]` refusal: "place_of_host refuses an address no NetworkService has"
#   * (helper) delete the `wc -l` clause of the single-place refusal: "place_of_host refuses an ambiguous match"
#   * (helper) delete the `[ -z "$addr" ]` refusal: "place_of_host refuses a host that does not resolve"
#   * read `uv run --frozen` for `--locked`: the uv wrapper refuses it and the run stops at "never saw 'begin A'"
#   * make the reserve block run for every verb: "interactive shell does not wait"
#   * move the reserve block above the --runtime-args refusal: "a refusal does not wait"
#   * delete `mkdir -p local/keys`: "a keyed call makes local/keys"
#   * move that mkdir out of the PIPELINE_KEYS_DIR block: "a call without PIPELINE_KEYS_DIR makes no local/"
#   * drop `:ro` from the keys mount: "the keys mount stays read-only"
#   * replace the mkdir's error with `|| true`: "a failed mkdir of local/keys stops before the container"
#
# Exit: 0 every case passed; 1 a case failed, the script or stub never started, the coordinator did not
# start, or it was run as root, where the unwritable directory case 11 makes does not deny a write.
set -u

if [ "$(id -u)" -eq 0 ]; then
    echo "kas-run-test: cannot seed an unwritable directory as root (case 11); run it as a normal user"
    exit 1
fi

root=$(cd "$(dirname "$0")/../.." && pwd)
shipped=${KAS_RUN_UNDER_TEST:-$root/tools/kas-run.sh}
scratch=$(mktemp -d)
finish() {
    local rc=$? f
    jobs -p | xargs -r kill 2>/dev/null
    pkill -f "$scratch/bin/" 2>/dev/null
    [ -z "${coordinator:-}" ] || kill "$coordinator" 2>/dev/null
    [ -z "${exporter:-}" ] || kill "$exporter" 2>/dev/null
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
export REAL_UV=$real_uv
export UV_CACHE_DIR=${UV_CACHE_DIR:-$("$real_uv" cache dir)}
export UV_PROJECT_ENVIRONMENT=$root/.venv
unset PIPELINE_KEYS_DIR KAS_RUN_TMP_DIR KAS_RUN_ENV BENCH_PRIORITY BENCH_HOLDS_BUILD COORD_FAIL ENGINE_FAIL KAS_CONTAINER_ENGINE
export HOME=$scratch/home
hs=$HOME/.local/share/bitbake-hashserv
mkdir -p "$hs" "$scratch/bin" "$scratch/containers"
log=$scratch/log
export LOG=$log
export CONTAINERS=$scratch/containers
export LG_LOG=$scratch/lg.log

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
[ -z "$name" ] || echo "$container" > "$CONTAINERS/$name"
wait "$container"
exit $?
STUB

# `docker stop NAME` ends the stand-in container of that name, as the engine does
cat > "$scratch/bin/docker" <<'STUB'
#!/bin/bash
echo "$*" >> "$LOG.engine"
[ -z "${ENGINE_FAIL:-}" ] || { echo "docker: stop failed" >&2; exit 1; }
[ "$1" = stop ] && [ -f "$CONTAINERS/$2" ] && kill "$(cat "$CONTAINERS/$2")" 2>/dev/null
exit 0
STUB

# Passes `uv run --locked --quiet labgrid-client ARGS` through to the real uv, and nothing else. It logs
# ARGS, fails the one command COORD_FAIL names, and notes a release made while the container still runs.
cat > "$scratch/bin/uv" <<'STUB'
#!/bin/bash
[ "$1 $2 $3 $4" = "run --locked --quiet labgrid-client" ] || { echo "uv wrapper: unexpected arguments: $*" >&2; exit 2; }
shift 4
echo "$*" >> "$LG_LOG"
args=("$@")
[ "${args[0]:-}" = -p ] && args=("${args[@]:2}")
cmd=${args[0]:-}
if [ -n "${COORD_FAIL:-}" ] && [ "$cmd" = "$COORD_FAIL" ]; then
    echo "labgrid-client: $cmd failed" >&2
    exit 1
fi
if [ "$cmd" = release ] && kill -0 "$(cat "$LOG.container" 2>/dev/null)" 2>/dev/null; then
    echo "released while the container ran" >> "$LOG.alive"
fi
exec "$REAL_UV" run --locked --quiet labgrid-client "$@"
STUB
chmod +x "$scratch/bin/kas-container" "$scratch/bin/docker" "$scratch/bin/uv"
export PATH=$scratch/bin:$PATH

mkcheckout() { # a scratch checkout of the script, its stubbed writers and the project the script runs uv in
    mkdir -p "$scratch/$1/tools" "$scratch/$1/meta-wisekiosk/classes"
    cp "$shipped" "$scratch/$1/tools/kas-run.sh"
    cp "$(dirname "$shipped")/place-lock.sh" "$scratch/$1/tools/place-lock.sh"
    printf '#!/bin/sh\nexit 0\n' > "$scratch/$1/meta-wisekiosk/classes/write-build-rev.sh"
    mkdir -p "$scratch/$1/meta-wisekiosk/recipes-wisekiosk/wisekiosk"
    : > "$scratch/$1/meta-wisekiosk/recipes-wisekiosk/wisekiosk/app-deps.py"
    chmod +x "$scratch/$1/tools/"*.sh "$scratch/$1/meta-wisekiosk/classes/"*.sh
    cp "$root/pyproject.toml" "$root/uv.lock" "$scratch/$1/"
}
for c in one two three four five six; do
    mkcheckout "$c"
done

free_port() {
    python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'
}
LG_COORDINATOR=127.0.0.1:$(free_port)
export LG_COORDINATOR
lgc() { (cd "$scratch/one" && "$REAL_UV" run --locked --quiet labgrid-client "$@"); }
mkdir -p "$scratch/coordinator-state"
(cd "$scratch/coordinator-state" && exec "$REAL_UV" run --project "$scratch/one" --locked --quiet labgrid-coordinator \
    -l "$LG_COORDINATOR" > "$scratch/coordinator.out" 2>&1) &
coordinator=$!
disown # so a bare `wait` waits for the builds, not for the coordinator
for _ in $(seq 1 200); do lgc places > /dev/null 2>&1 && break; sleep 0.1; done
if ! lgc places > /dev/null 2>&1; then
    echo "FAIL  the labgrid coordinator did not start on $LG_COORDINATOR"
    sed 's/^/      coordinator: /' "$scratch/coordinator.out"
    exit 1
fi
lgc -p build create > /dev/null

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
place_idle() { # no reservation, and the place not acquired, on the coordinator
    [ -z "$(lgc reservations)" ] && lgc -p build show | grep -qE "^ *acquired: None"
}
coord_idle() { # the coordinator is idle, given up to five seconds for a dying call's cleanup
    local _
    for _ in $(seq 1 10); do
        place_idle && return 0
        sleep 0.5
    done
    return 1
}
reset_coordinator() { # free the place and every reservation a case left on purpose
    local token
    lgc -p build release > /dev/null 2>&1
    for token in $(lgc reservations | sed -n "s/^Reservation '\(.*\)':/\1/p"); do
        lgc cancel-reservation "$token" > /dev/null 2>&1
    done
}
no_waiter_left() { # no `labgrid-client wait` of this run is still polling
    local _ pid
    for _ in $(seq 1 30); do
        for pid in $(pgrep -f "labgrid-client wait"); do
            grep -qaF "HOME=$HOME" "/proc/$pid/environ" 2>/dev/null && continue 2
        done
        return 0
    done
    return 1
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

# 1. three builds take turns, never overlapping: a holder, a waiter at BENCH_PRIORITY=-1 and, asking
# later, a waiter at the default priority. Each says it is taking the place; the reservations carry the
# priorities the script sends, which the coordinator holds; a waiter's exit status is kas-container's;
# nothing is left behind. Which waiter goes first is labgrid's scheduling. Each handover costs the
# coordinator several seconds, so this one run carries them all.
: > "$log"
: > "$LG_LOG"
rm -f "$release"
(cd "$scratch/one" && RELEASE="$release" TAG=A tools/kas-run.sh build a.yaml > "$scratch/a.out" 2>&1) &
await "begin A"
(cd "$scratch/two" && BENCH_PRIORITY=-1 EXITS=9 TAG=B timeout 120 tools/kas-run.sh build b.yaml > "$scratch/b.out" 2>&1; echo "$?" > "$scratch/rcB") &
await_waiting "$scratch/b.out"
(cd "$scratch/three" && TAG=C timeout 120 tools/kas-run.sh build c.yaml > "$scratch/c.out" 2>&1) &
await_waiting "$scratch/c.out"
reservations=$(lgc reservations)
let_go
never_overlap() { # each build ends before the next begins, and the holder came first
    [ "$(wc -l < "$log")" -eq 6 ] && [ "$(sed -n 1p "$log")" = "begin A" ] \
        && [ "$(awk 'NR % 2 == 1 { sub(/^begin /, ""); b = $0 } NR % 2 == 0 { sub(/^end /, ""); if ($0 != b) bad++ } END { print bad + 0 }' "$log")" -eq 0 ]
}
check "builds never overlap" never_overlap
check "a build says it is taking the build place" grep -q "taking the build place" "$scratch/b.out"
check "a waiting build's output does not carry the coordinator's poll lines" not grep -q "state: waiting" "$scratch/b.out"
check "the reservation carries BENCH_PRIORITY" grep -qx "reserve --shell --prio -1 name=build" "$LG_LOG"
check "the reservation's priority is 0 when BENCH_PRIORITY is unset" grep -qx "reserve --shell --prio 0 name=build" "$LG_LOG"
coordinator_holds_the_priorities() { # labgrid lists a priority only when it is not 0
    [ "$(printf '%s\n' "$reservations" | grep -c "^Reservation")" -eq 3 ] \
        && [ "$(printf '%s\n' "$reservations" | grep -c "prio:")" -eq 1 ] \
        && printf '%s\n' "$reservations" | grep -q "prio: -1.0"
}
check "the coordinator holds the priorities the script sent" coordinator_holds_the_priorities
check "a waiter's exit status is kas-container's" test "$(cat "$scratch/rcB")" -eq 9
check "the place and the queue are empty after three builds" coord_idle

# 2. a killed holder, its own process group killed whole, releases the place and cancels its reservation
: > "$log"
: > "$LG_LOG"
rm -f "$release"
(cd "$scratch/one" && RELEASE="$release" TAG=A exec setsid tools/kas-run.sh build a.yaml > "$scratch/2a.out" 2>&1) &
holder=$!
await "begin A"
(cd "$scratch/two" && TAG=B timeout 120 tools/kas-run.sh build b.yaml > "$scratch/2b.out" 2>&1) &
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
hold
: > "$LG_LOG"
(cd "$scratch/two" && TAG=S tools/kas-run.sh shell s.yaml > "$scratch/4.out" 2>&1)
ran_beside_holder() { has "end S" && not has "end A" && [ ! -s "$LG_LOG" ]; }
check "interactive shell does not wait" ran_beside_holder
let_go
shell_reserves() { # the shell call with these arguments reserves the place
    : > "$log"
    : > "$LG_LOG"
    (cd "$scratch/two" && TAG=C tools/kas-run.sh shell s.yaml "$@" > "$scratch/c.out" 2>&1)
    has "end C" && grep -q '^reserve ' "$LG_LOG" && grep -qx -- "-p build acquire" "$LG_LOG"
}
for words in "-c|bitbake x" "--command=bitbake x" "-kc|bitbake x"; do
    IFS='|' read -r -a args <<< "$words"
    check "shell <config> ${args[0]} reserves" shell_reserves "${args[@]}"
done

# 5. a coordinator nothing listens on stops the call before the container, with the script's own message
: > "$log"
(cd "$scratch/one" && LG_COORDINATOR=127.0.0.1:$(free_port) TAG=L tools/kas-run.sh build a.yaml > "$scratch/5.out" 2>&1)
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
only_the_holder_reserved() {
    local _
    for _ in $(seq 1 20); do
        [ "$(lgc reservations | grep -c "^Reservation")" -eq 1 ] && return 0
        sleep 0.5
    done
    return 1
}
check "an interrupted waiter's reservation is cancelled" only_the_holder_reserved
let_go
interrupted_never_built() { [ "$was_waiting" -eq 0 ] && not has "begin B"; }
check "a waiter interrupted while it waits never builds" interrupted_never_built
check "no labgrid-client wait outlives its case" no_waiter_left

# 10. a keyed call makes local/keys, as the caller, before the container starts, and the keys mount stays
# read-only; a call without PIPELINE_KEYS_DIR makes nothing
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
mkdir -p "$scratch/six/local"
chmod 555 "$scratch/six/local"
rm -f "$log.local"
out=$(cd "$scratch/six" && PIPELINE_KEYS_DIR="$scratch/keys-src" tools/kas-run.sh build k.yaml 2>&1)
rc=$?
chmod 755 "$scratch/six/local"
stopped_early() { [ "$rc" -ne 0 ] && [ ! -e "$log.local" ] && printf '%s' "$out" | grep -q "$scratch/six/local/keys" && coord_idle; }
check "a failed mkdir of local/keys stops before the container, names the path and frees the place" stopped_early

check "no labgrid-client wait outlives the run" no_waiter_left

# 13. a caller that already holds the place (BENCH_HOLDS_BUILD=1) neither reserves nor acquires, and runs
# beside a holder
: > "$log"
hold
: > "$LG_LOG"
(cd "$scratch/two" && BENCH_HOLDS_BUILD=1 TAG=H tools/kas-run.sh build h.yaml > "$scratch/13.out" 2>&1)
ran_beside_holder_without_coordinator() { has "end H" && not has "end A" && [ ! -s "$LG_LOG" ]; }
check "BENCH_HOLDS_BUILD=1 builds without reserving or acquiring" ran_beside_holder_without_coordinator
let_go

# 14. a coordinator command that fails (COORD_FAIL names it; every other command runs on the coordinator)
# ends the call without a build when it fails before the build, with the reservation cancelled and the
# place released in case it was acquired; a failing release or cancel is reported and does not change the
# build's status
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
reset_coordinator
check "a failing cancel is reported and the build's status kept" reported_and_status_kept cancel-reservation "cancel reservation"
reset_coordinator

# 15. SIGTERM to the script alone stops the container through the engine, by the name the script gave it,
# and the place is released only after the container has ended; a caller that does not hold the place
# names no container and stops nothing; a failing stop changes neither the exit status nor the release
: > "$log"
: > "$LG_LOG"
rm -f "$release" "$log.engine" "$log.alive" "$log.args" "$CONTAINERS"/*
(cd "$scratch/one" && RELEASE="$release" TAG=T exec tools/kas-run.sh build t.yaml > "$scratch/15.out" 2>&1) &
termed=$!
await "begin T"
for _ in $(seq 1 100); do compgen -G "$CONTAINERS/*" > /dev/null && break; sleep 0.1; done
kill -TERM "$termed"
wait "$termed" 2>/dev/null
cname=$(sed -n 's/.*--name \([^ ]*\).*/\1/p' "$log.args")
termed_script_stops_the_container() {
    [ -n "$cname" ] && grep -qx "stop $cname" "$log.engine" && not has "end T" && [ ! -e "$log.alive" ] \
        && grep -qx -- "-p build release" "$LG_LOG" && coord_idle
}
check "SIGTERM to the script alone stops the container by its name, then releases the place" termed_script_stops_the_container
rm -f "$release" "$log.engine" "$log.args"
(cd "$scratch/one" && BENCH_HOLDS_BUILD=1 tools/kas-run.sh build n.yaml > "$scratch/15n.out" 2>&1)
(cd "$scratch/one" && tools/kas-run.sh shell s.yaml > "$scratch/15s.out" 2>&1)
check "a caller that does not hold the place names no container and stops nothing" \
    not grep -q -e "--name" "$log.args"
check "a caller that does not hold the place runs no engine stop" test ! -e "$log.engine"
: > "$LG_LOG"
(cd "$scratch/one" && ENGINE_FAIL=1 EXITS=5 TAG=T tools/kas-run.sh build t.yaml > "$scratch/15f.out" 2>&1)
rc=$?
check "a failing engine stop changes neither the exit status nor the release" \
    test "$rc" -eq 5 -a "$(grep -cx -- '-p build release' "$LG_LOG")" -eq 1

# 16. the place is acquired while the build runs, and the coordinator is clean afterwards
: > "$log"
rm -f "$release"
(cd "$scratch/one" && RELEASE="$release" TAG=R tools/kas-run.sh build r.yaml > "$scratch/16.out" 2>&1) &
await "begin R"
place_acquired() { lgc -p build show | grep -E "^ *acquired: " | grep -qv "None"; }
check "the place is acquired while the build runs" place_acquired
let_go
check "the place is released and no reservation is left after the build" coord_idle

# 17. place_of_host, against a NetworkService a real exporter offers the coordinator. 127.0.0.1 is the
# resolved host, reached by the name localhost; 127.0.0.2 resolves but no NetworkService has it; the
# .invalid name never resolves.
cat > "$scratch/exporter.yaml" <<'YAML'
group:
  NetworkService:
    address: 127.0.0.1
    username: root
YAML
(cd "$scratch/coordinator-state" && exec "$REAL_UV" run --project "$scratch/one" --locked --quiet labgrid-exporter \
    -c "$LG_COORDINATOR" -n exp "$scratch/exporter.yaml" > "$scratch/exporter.out" 2>&1) &
exporter=$!
disown
for _ in $(seq 1 100); do lgc -v resources 2> /dev/null | grep -q "'address': '127.0.0.1'" && break; sleep 0.1; done
if ! lgc -v resources | grep -q "'address': '127.0.0.1'"; then
    echo "FAIL  the labgrid exporter did not offer its NetworkService"
    sed 's/^/      exporter: /' "$scratch/exporter.out"
    exit 1
fi
lgc -p lab create > /dev/null
lgc -p lab add-match exp/group/NetworkService > /dev/null
place_of_host() { # name, host: the function under test, run as the script that ships it runs it
    (cd "$scratch/one" && . tools/place-lock.sh && place_of_host "$@")
}
place_of_resolved_host() {
    [ "$(place_of_host rot user@localhost 2> "$scratch/17a.err")" = lab ]
}
check "place_of_host maps a resolved host to its place" place_of_resolved_host
refused_with() { # the host, then the words its message holds; no stdout, nonzero, nothing reserved
    local out
    out=$(place_of_host rot "$1" 2> "$scratch/17.err") && return 1
    [ -z "$out" ] && grep -q -- "$2" "$scratch/17.err" && coord_idle
}
check "place_of_host refuses an address no NetworkService has" refused_with 127.0.0.2 "has address 127.0.0.2"
check "place_of_host refuses a host that does not resolve" refused_with no-such-host.invalid "cannot resolve"
lgc -p lab2 create > /dev/null
lgc -p lab2 add-match exp/group/NetworkService > /dev/null
check "place_of_host refuses an ambiguous match" refused_with 127.0.0.1 "no single place matches"

echo "kas-run: $fails case(s) failed"
[ "$fails" -eq 0 ]
