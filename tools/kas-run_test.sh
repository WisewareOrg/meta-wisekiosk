#!/usr/bin/env bash
# Unit test for tools/kas-run.sh: the keys directory and the refused container arguments.
#
#   tools/kas-run_test.sh
#
# Runs the SHIPPED script (or the one named by KAS_RUN_UNDER_TEST) from scratch checkouts. LG_COORDINATOR
# names a port nothing listens on, and recording stand-ins for `uv`, `bench` and `labgrid-client` that fail
# are first on PATH, so no case can reach a real coordinator or take a place. The `uv` stand-in passes exactly
# `uv run --locked kas-container <args>` to a recording kas-container off PATH; a `kas-container` on PATH fails
# and records the call. Stubbed besides are the build-input writers. HOME is a scratch directory;
# nothing touches the host's hashserv directory, Docker or a real build.
#
# Cases: a keyed call makes local/keys as the caller before the container starts, with the mount still
# read-only, and a call naming KAS_RUN_TMP_DIR mounts it read-write at the same path; an unkeyed call makes nothing; a failed mkdir of local/keys stops before the container and names
# the path; --runtime-args is refused with status 2 and the container never starts; each of SSTATE_DIR and
# DL_DIR, unset or naming a missing directory or a regular file, stops the run before the writers and the container and names
# the variable; the script takes no place, so none of uv, bench or labgrid-client is called by any case, beyond
# `uv run --locked kas-container`, and no case runs a kas-container on PATH.
# Every other case runs with both cache variables naming existing scratch directories.
#
# Exit: 0 every case passed; 1 a case failed or it was run as root, where the unwritable directory the
# failed-mkdir case makes does not deny a write.
set -u

if [ "$(id -u)" -eq 0 ]; then
    echo "kas-run_test: cannot seed an unwritable directory as root; run it as a normal user"
    exit 1
fi

root=$(cd "$(dirname "$0")/.." && pwd)
shipped=${KAS_RUN_UNDER_TEST:-$root/tools/kas-run.sh}
scratch=$(mktemp -d)
finish() {
    local rc=$?
    chmod -R u+rwx "$scratch" 2>/dev/null
    if [ "$rc" -eq 0 ]; then
        rm -rf "$scratch"
        return
    fi
    echo "kas-run_test: scratch kept at $scratch"
}
trap finish EXIT

unset PIPELINE_KEYS_DIR KAS_RUN_TMP_DIR KAS_RUN_ENV
export HOME=$scratch/home
export SSTATE_DIR=$scratch/sstate DL_DIR=$scratch/downloads
mkdir -p "$HOME/.local/share/bitbake-hashserv" "$scratch/bin" "$SSTATE_DIR" "$DL_DIR"
log=$scratch/log
export LOG=$log
export LG_COORDINATOR=127.0.0.1:1
export PLACE_CALLS=$scratch/place-calls

export KAS_RECORDER=$scratch/kas-container
cat > "$KAS_RECORDER" <<'STUB'
#!/bin/sh
echo "begin writers_ran_first=$([ -e "$LOG.writers" ] && echo yes || echo no)" >> "$LOG"
echo "local=$([ -d local ] && echo yes || echo no) keys_owner=$(stat -c %u local/keys 2>/dev/null || echo none)" >> "$LOG.local"
echo "$*" >> "$LOG.args"
STUB
for tool in bench labgrid-client kas-container; do
    # shellcheck disable=SC2016 # the stub expands its own arguments
    printf '#!/bin/sh\necho "%s $*" >> "$PLACE_CALLS"\nexit 99\n' "$tool" > "$scratch/bin/$tool"
done
cat > "$scratch/bin/uv" <<'STUB'
#!/bin/sh
if [ "$1 $2 $3" = "run --locked kas-container" ]; then
    shift 3
    exec "$KAS_RECORDER" "$@"
fi
echo "uv $*" >> "$PLACE_CALLS"
exit 99
STUB
chmod +x "$scratch/bin/"* "$KAS_RECORDER"
export PATH=$scratch/bin:$PATH

mkcheckout() { # a scratch checkout of the script and its stubbed build-input writers
    mkdir -p "$scratch/$1/tools" "$scratch/$1/meta-wisekiosk/classes" "$scratch/$1/meta-wisekiosk/recipes-wisekiosk/wisekiosk"
    cp "$shipped" "$scratch/$1/tools/kas-run.sh"
    # shellcheck disable=SC2016 # the stub expands its own variable
    printf '#!/bin/sh\necho writer >> "$LOG.writers"\n' > "$scratch/$1/meta-wisekiosk/classes/write-build-rev.sh"
    : > "$scratch/$1/meta-wisekiosk/recipes-wisekiosk/wisekiosk/app-deps.py"
    chmod +x "$scratch/$1/tools/"*.sh "$scratch/$1/meta-wisekiosk/classes/"*.sh
}
for c in keyed unkeyed unwritable refused cache; do
    mkcheckout "$c"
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
        [ ! -s "$scratch/out" ] || sed 's/^/      out: /' "$scratch/out"
        [ ! -s "$PLACE_CALLS" ] || sed 's/^/      place call: /' "$PLACE_CALLS"
        fails=$((fails + 1))
    fi
}

# 1. a keyed call makes local/keys as the caller before the container starts, and the mount stays read-only
mkdir -p "$scratch/keys-src"
: > "$scratch/a-file"
(cd "$scratch/keyed" && KAS_RUN_TMP_DIR="$scratch/run" PIPELINE_KEYS_DIR="$scratch/keys-src" tools/kas-run.sh build k.yaml > "$scratch/out" 2>&1)
check "a keyed call makes local/keys as the caller before the container starts" \
    grep -qx "local=yes keys_owner=$(id -u)" "$log.local"
check "the keys mount stays read-only" grep -q -- "-v $scratch/keys-src:/work/local/keys:ro" "$log.args"
check "the build-input writers run before the container" grep -qx "begin writers_ran_first=yes" "$log"
check "the run directory is mounted read-write at the same path" grep -q -- "-v $scratch/run:$scratch/run " "$log.args"

# 2. an unkeyed call makes nothing
rm -f "$log.local"
(cd "$scratch/unkeyed" && tools/kas-run.sh build n.yaml > "$scratch/out" 2>&1)
check "a call without PIPELINE_KEYS_DIR makes no local/" grep -qx "local=no keys_owner=none" "$log.local"

# 3. a failed mkdir of local/keys stops before the container and names the path
mkdir -p "$scratch/unwritable/local"
chmod 555 "$scratch/unwritable/local"
rm -f "$log.local"
out=$(cd "$scratch/unwritable" && PIPELINE_KEYS_DIR="$scratch/keys-src" tools/kas-run.sh build k.yaml 2>&1)
rc=$?
chmod 755 "$scratch/unwritable/local"
stopped_early() { [ "$rc" -ne 0 ] && [ ! -e "$log.local" ] && printf '%s' "$out" | grep -q "$scratch/unwritable/local/keys"; }
check "a failed mkdir of local/keys stops before the container and names the path" stopped_early

# 4. --runtime-args is refused with status 2, and the container never starts
rm -f "$log.local"
(cd "$scratch/refused" && tools/kas-run.sh build x.yaml --runtime-args y > "$scratch/out" 2>&1)
rc=$?
refused() { [ "$rc" -eq 2 ] && grep -q -- "--runtime-args not allowed" "$scratch/out" && [ ! -e "$log.local" ]; }
check "--runtime-args is refused with status 2 and the container never starts" refused

# 5. each cache variable, unset or naming a missing directory or a regular file, stops the run before the writers and the
# container, naming the variable
for var in SSTATE_DIR DL_DIR; do
    for how in unset missing file; do
        rm -f "$log.local" "$log.writers"
        if [ "$how" = unset ]; then
            out=$(cd "$scratch/cache" && env -u "$var" tools/kas-run.sh build c.yaml 2>&1)
        elif [ "$how" = file ]; then
            out=$(cd "$scratch/cache" && env "$var=$scratch/a-file" tools/kas-run.sh build c.yaml 2>&1)
        else
            out=$(cd "$scratch/cache" && env "$var=$scratch/no-such-dir" tools/kas-run.sh build c.yaml 2>&1)
        fi
        rc=$?
        printf '%s\n' "$out" > "$scratch/out"
        cache_refused() { [ "$rc" -eq 1 ] && [ ! -e "$log.local" ] && [ ! -e "$log.writers" ] && printf '%s' "$out" | grep -q "$var"; }
        check "$var $how stops the run before the writers and the container, naming $var" cache_refused
    done
done

# 6. the script takes no place: it calls only `uv run --locked kas-container`, never bench or labgrid-client, so it cannot deadlock under `bench exec build`
no_place_taken() { [ ! -e "$PLACE_CALLS" ]; }
check "kas-run.sh calls none of uv (but uv run --locked kas-container), bench, labgrid-client or a kas-container on PATH" no_place_taken

echo "kas-run: $fails case(s) failed"
[ "$fails" -eq 0 ]
