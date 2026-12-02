# shellcheck shell=bash
# Sourced, never run: holds one labgrid place on the host's coordinator (LG_COORDINATOR, else
# labgrid's default address) for as long as a caller needs it. The caller runs with `set -e`, from
# the repository root, with `uv` on PATH.
#
#   place_lock <name> <place>    reserve the place with priority $BENCH_PRIORITY (0 when unset),
#                                wait for it, acquire it; <name> prefixes the messages
#   place_unlock                 stop the wait, release the place, cancel the reservation
#   place_of_host <name> <host>  print the one place whose resource has <host>'s address
#
# PLACE_LOCK_TOKEN is non-empty while a reservation is held; a caller may test it.
#
# The helper sets no trap: the caller's one EXIT trap calls place_unlock after its own cleanup.
# SIGKILL cannot be handled and leaves the place held until `labgrid-client -p <place> release`
# and `labgrid-client cancel-reservation <token>`.

PLACE_LOCK_TOKEN=""
_place_held=""
_place_waiter=""
_place_name=""
_place_of=""

_place_lg() { uv run --locked --quiet labgrid-client "$@"; }

place_lock() {
    local out
    _place_name=$1 _place_of=$2
    out=$(_place_lg reserve --shell --prio "${BENCH_PRIORITY:-0}" "name=$2") \
        || { echo "$1: cannot reserve the $2 place: is uv on PATH and the labgrid coordinator reachable?" >&2; exit 1; }
    PLACE_LOCK_TOKEN=${out#export LG_TOKEN=}
    echo "$(basename "$1" .sh): taking the $2 place (priority ${BENCH_PRIORITY:-0})" >&2
    _place_lg wait "$PLACE_LOCK_TOKEN" > /dev/null &
    _place_waiter=$!
    wait "$_place_waiter"
    _place_waiter=""
    _place_held=1
    _place_lg -p "$2" acquire >&2
}

place_unlock() {
    if [ -n "$_place_waiter" ]; then
        kill "$_place_waiter" 2>/dev/null || true
        wait "$_place_waiter" 2>/dev/null || true
        _place_waiter=""
    fi
    if [ -n "$_place_held" ]; then
        _place_lg -p "$_place_of" release || echo "$_place_name: cannot release the $_place_of place" >&2
        _place_held=""
    fi
    if [ -n "$PLACE_LOCK_TOKEN" ]; then
        _place_lg cancel-reservation "$PLACE_LOCK_TOKEN" || echo "$_place_name: cannot cancel reservation $PLACE_LOCK_TOKEN" >&2
        PLACE_LOCK_TOKEN=""
    fi
}

place_of_host() {
    local name=$1 host=${2#*@} resolved addr resources places rpath place
    resolved=$(ssh -G "$host" 2>/dev/null | awk '$1 == "hostname" { print $2 }' | head -n 1) || resolved=
    resolved=${resolved:-$host}
    addr=$(getent ahostsv4 "$resolved" 2>/dev/null | awk 'NR == 1 { print $1 }') || addr=
    if [ -z "$addr" ]; then
        echo "$name: cannot resolve $host to an address" >&2
        return 1
    fi
    resources=$(_place_lg -v resources) || { echo "$name: cannot list the coordinator's resources" >&2; return 1; }
    rpath=$(awk -v want="'address': '$addr'" '
        /^ *Resource .NetworkService. \(/ { p = $0; sub(/^[^(]*\(/, "", p); sub(/\[.*$/, "", p); sub(/\).*$/, "", p) }
        index($0, want) { print p }
    ' <<< "$resources")
    places=$(_place_lg -v places) || { echo "$name: cannot list the coordinator's places" >&2; return 1; }
    place=$(awk -v rpath="$rpath" '
        /^Place / { cur = $2; gsub(/[^A-Za-z0-9_.-]/, "", cur); inm = 0; next }
        /^  matches:/ { inm = 1; next }
        /^  [a-z]/ { inm = 0 }
        inm && rpath != "" && $1 == rpath { print cur }
    ' <<< "$places")
    if [ -z "$rpath" ]; then
        echo "$name: no NetworkService in \`labgrid-client -v resources\` has address $addr" >&2
        return 1
    fi
    if [ -z "$place" ] || [ "$(wc -l <<< "$place")" -ne 1 ]; then
        echo "$name: no single place matches $rpath" >&2
        return 1
    fi
    echo "$place"
}
