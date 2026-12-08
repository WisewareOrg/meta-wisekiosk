#!/usr/bin/env bash
# Self-test for the refusals of tools/flash.sh and tools/rotate.sh that need no
# board, card or coordinator.
#
#   tests/prechecks/host-refusals-test.sh
#
# flash.sh writes to a block device and refuses one whose sysfs `removable` is not 1,
# with no override. The device here is the first loop device, whose `removable` is 0; it must exist
# and the run fails if it does not (a skip would read as green). The image arguments name files that
# do not exist, so a tool that checked them first, or not at all, names the missing image instead of
# the device, and the case fails.
#
# rotate.sh runs from a scratch checkout holding only the script and, for the build step, a stand-in
# tools/kas-run.sh that leaves a bundle where the script looks for one. A recording `uv` that exits 0 heads
# rotate's PATH, so a call reaching the exec into `bench exec` is seen and never reaches a bench or a
# coordinator; LG_COORDINATOR names a port nothing listens on. `build` and `run` validate their arguments
# first: each refusal here is judged by its message and by the stand-in never having been called, and each
# valid call by the argv it hands the stand-in, the paths absolute in the place's tree. Its refusals: a bad argument
# count or an unknown step exits 2 with the usage; keygen refuses to overwrite key material and does not
# refuse a fresh directory; build refuses the same directory for the old and the new key, and a new keydir
# without its key; run <board> <new-keydir> refuses a new keydir without its certificate; build-held, the
# step run under the build hold, fails closed when debugfs is missing, and with a debugfs on PATH it
# reaches the next check instead.
#
# TO WATCH THIS FAIL -- run it against a scratch copy of the tools, one seed each, with
# TOOLS_UNDER_TEST=<dir holding flash.sh and rotate.sh>:
#   * flash.sh: delete the removable check: "refuses a device whose sysfs removable is 0"
#   * flash.sh: `!= 1` to `!= 0` in that check: the same case
#   * flash.sh: move the check below the image-exists test: the same case
#   * rotate.sh: delete the `-e "$key"` overwrite test in cmd_keygen: "keygen refuses to overwrite ..."
#   * rotate.sh: make the same-directory test always false: "build refuses the same directory ..."
#   * rotate.sh: delete the `command -v debugfs` refusal: "build-held fails closed when debugfs is missing"
#   * rotate.sh: make that refusal unconditional: "with a debugfs on PATH build-held reaches the rootfs check"
#   * rotate.sh: move the same-directory test after the exec: "build refuses the same directory ..."
#   * rotate.sh: move the signing.cert.pem test of `run` after the exec: "run refuses a new keydir without its certificate"
#
# Exit: 0 every case passed; 1 a case failed or the loop device is absent.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
TOOLS=${TOOLS_UNDER_TEST:-$HERE/../../tools}
DEVICE=/dev/loop0

TOP=$(mktemp -d)
trap 'rm -rf "$TOP"' EXIT

pass=0
fail=0
ok() {
    printf 'ok    %s\n' "$1"
    pass=$((pass + 1))
}
bad() {
    printf 'FAIL  %s\n' "$1"
    [ $# -gt 1 ] && printf '        %s\n' "$2"
    fail=$((fail + 1))
}
expect() { # name, then 0 when the case held
    local name=$1 held=$2 detail=${3:-}
    if [ "$held" -eq 0 ]; then ok "$name"; else bad "$name" "$detail"; fi
}

if [ ! -b "$DEVICE" ] || [ "$(cat "/sys/block/$(basename "$DEVICE")/removable" 2>/dev/null)" != 0 ]; then
    bad "$DEVICE is a block device whose sysfs removable is 0" "the removable-device cases need it; load the loop module"
    printf '\npass=%s fail=%s\n' "$pass" "$fail"
    exit 1
fi

# --- flash.sh: a device that is not removable -------------
refuses_non_removable() { # the tool, then its arguments after the device
    local tool=$1 out rc
    shift
    out=$(bash "$TOOLS/$tool" "$DEVICE" "$@" 2>&1)
    rc=$?
    expect "$tool refuses a device whose sysfs removable is 0" \
        "$([ "$rc" -eq 1 ] && [[ $out == *"is not a removable device"* ]] && echo 0 || echo 1)" "rc=$rc: $out"
}
refuses_non_removable flash.sh "$TOP/no.wic.bz2" "$TOP/no.ext4" "$TOP/no.pem"

out=$(bash "$TOOLS/flash.sh" "$DEVICE" a b 2>&1)
rc=$?
expect "flash.sh with three arguments exits 2 with the usage" \
    "$([ "$rc" -eq 2 ] && [[ $out == *usage* ]] && echo 0 || echo 1)" "rc=$rc: $out"

# --- rotate.sh: refusals that need only the host ---------------------------
R=$TOP/checkout
mkdir -p "$R/tools"
cp "$TOOLS/rotate.sh" "$R/tools/"
cat > "$R/tools/kas-run.sh" <<'STUB'
#!/bin/sh
# stand-in build: records its argv, leaves the bundle rotate.sh looks for
printf '%s\n' "$*" >> "${KAS_CALLS:-/dev/null}"
dir=build/tmp-$MACHINE/deploy/images/$MACHINE
mkdir -p "$dir"
: > "$dir/update-bundle-$MACHINE.raucb"
STUB
chmod +x "$R/tools/kas-run.sh"
export LG_COORDINATOR=127.0.0.1:1
UVBIN=$TOP/uvbin
UV_CALLS=$TOP/uv-calls
mkdir -p "$UVBIN"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\nexit 0\n' "$UV_CALLS" > "$UVBIN/uv"
chmod +x "$UVBIN/uv"
rotate() { (cd "$R" && PATH=$UVBIN:$PATH "$@"); }
no_uv_call() { [ ! -e "$UV_CALLS" ]; }

out=$(rotate bash tools/rotate.sh 2>&1)
expect "the usage names no kas-config argument" \
    "$([[ $out == *usage:* && $out != *kas-config* ]] && echo 0 || echo 1)" "$out"

for args in "" "frobnicate" "keygen" "keygen a b c" "build" "run onlyboard"; do
    # shellcheck disable=SC2086
    out=$(rotate bash tools/rotate.sh $args 2>&1)
    rc=$?
    expect "rotate.sh '$args' exits 2 with the usage" \
        "$([ "$rc" -eq 2 ] && [[ $out == *usage:* ]] && echo 0 || echo 1)" "rc=$rc: $out"
done

mkdir -p "$TOP/taken"
: > "$TOP/taken/signing.key.pem"
out=$(rotate bash tools/rotate.sh keygen "$TOP/taken" 2>&1)
rc=$?
expect "keygen refuses to overwrite key material and leaves it alone" \
    "$([ "$rc" -eq 1 ] && [[ $out == *"refusing to overwrite"* ]] && [ ! -s "$TOP/taken/signing.key.pem" ] \
        && [ ! -e "$TOP/taken/signing.cert.pem" ] && echo 0 || echo 1)" "rc=$rc: $out"
out=$(rotate bash tools/rotate.sh keygen "$TOP/fresh" 2>&1)
rc=$?
expect "keygen writes a pair into a fresh directory" \
    "$([ "$rc" -eq 0 ] && [ -s "$TOP/fresh/signing.key.pem" ] && [ -s "$TOP/fresh/signing.cert.pem" ] && echo 0 || echo 1)" \
    "rc=$rc: $out"

mkdir -p "$TOP/old"
cp "$TOP/fresh/signing.key.pem" "$TOP/fresh/signing.cert.pem" "$TOP/old/"
out=$(OLD_KEYDIR=$TOP/old MACHINE=m rotate bash tools/rotate.sh build "$TOP/old" 2>&1)
rc=$?
expect "build refuses the same directory for the old and the new key" \
    "$([ "$rc" -eq 1 ] && [[ $out == *"same directory"* ]] && echo 0 || echo 1)" \
    "rc=$rc: $out"

# build and run validate before the exec: the recording uv is never called by a refusal
mkdir -p "$TOP/nokeys"
rm -f "$UV_CALLS"
out=$(OLD_KEYDIR=$TOP/old MACHINE=m rotate bash tools/rotate.sh build "$TOP/nokeys" 2>&1)
rc=$?
expect "build refuses a new keydir without its signing key before the exec" \
    "$([ "$rc" -eq 1 ] && [[ $out == *signing.key.pem* ]] && no_uv_call && echo 0 || echo 1)" "rc=$rc: $out"
rm -f "$UV_CALLS"
out=$(rotate bash tools/rotate.sh run some-board "$TOP/nokeys" 2>&1)
rc=$?
expect "run refuses a new keydir without its certificate before the exec" \
    "$([ "$rc" -eq 1 ] && [[ $out == *signing.cert.pem* ]] && no_uv_call && echo 0 || echo 1)" "rc=$rc: $out"

# a valid call reaches the exec with the keydir and the output directory absolute, whatever the cwd it was given
mkdir -p "$TOP/new"
cp "$TOP/fresh/signing.key.pem" "$TOP/fresh/signing.cert.pem" "$TOP/new/"
real_new=$(realpath -- "$TOP/new")
real_out=$(realpath -- "$R")/build/rotation
rm -f "$UV_CALLS"
out=$(OLD_KEYDIR=$TOP/old MACHINE=m rotate bash tools/rotate.sh build ../new 2>&1)
rc=$?
expect "build with a relative new keydir execs bench exec build with absolute paths" \
    "$([ "$rc" -eq 0 ] && [ "$(cat "$UV_CALLS" 2>/dev/null)" = \
        "run --locked bench exec build -- tools/rotate.sh build-held $real_new $real_out" ] && echo 0 || echo 1)" \
    "rc=$rc: $out; uv: $(cat "$UV_CALLS" 2>/dev/null)"
mkdir -p "$R/build/rotation"
: > "$R/build/rotation/transition.raucb"
: > "$R/build/rotation/new-signed.raucb"
rm -f "$UV_CALLS"
out=$(rotate bash tools/rotate.sh run some-board ../new 2>&1)
rc=$?
expect "run with a relative new keydir execs bench exec on the board with absolute paths" \
    "$([ "$rc" -eq 0 ] && [ "$(cat "$UV_CALLS" 2>/dev/null)" = \
        "run --locked bench exec some-board -- tools/rotate.sh run-held some-board $real_new $real_out" ] && echo 0 || echo 1)" \
    "rc=$rc: $out; uv: $(cat "$UV_CALLS" 2>/dev/null)"

# build past the key checks: the old and the new key differ, so it reaches the debugfs check
NOBIN=$TOP/nodebugfs
mkdir -p "$NOBIN"
for tool in bash cat chmod cp dirname basename install mkdir openssl realpath sed; do
    ln -s "$(type -P "$tool")" "$NOBIN/$tool"
done
out=$(cd "$R" && PATH=$NOBIN OLD_KEYDIR=$TOP/old MACHINE=m bash tools/rotate.sh build-held "$TOP/new" "$TOP/out" 2>&1)
rc=$?
# the same-directory test compares realpaths, so a copy of the same key is a different directory
expect "build-held fails closed when debugfs is missing" \
    "$([ "$rc" -eq 1 ] && [[ $out == *"debugfs missing"* ]] && echo 0 || echo 1)" "rc=$rc: $out"

WITHBIN=$TOP/withdebugfs
cp -a "$NOBIN" "$WITHBIN"
printf '#!/bin/sh\nexit 1\n' > "$WITHBIN/debugfs"
chmod +x "$WITHBIN/debugfs"
out=$(cd "$R" && PATH=$WITHBIN OLD_KEYDIR=$TOP/old MACHINE=m bash tools/rotate.sh build-held "$TOP/new" "$TOP/out" 2>&1)
rc=$?
expect "with a debugfs on PATH build-held reaches the rootfs check" \
    "$([ "$rc" -eq 1 ] && [[ $out == *"no rootfs at"* ]] && echo 0 || echo 1)" "rc=$rc: $out"

# build-held derives the kas file from MACHINE: both builds name kiosk-<machine>.yaml. It is driven directly,
# because `build` execs into the recording uv and never reaches kas-run.sh.
KAS_CALLS=$TOP/kas-calls
rm -f "$KAS_CALLS"
out=$(KAS_CALLS=$KAS_CALLS OLD_KEYDIR=$TOP/old MACHINE=m rotate bash tools/rotate.sh build-held "$TOP/new" "$TOP/out" 2>&1)
rc=$?
expect "build-held with MACHINE=m builds both bundles from kiosk-m.yaml" \
    "$([ "$(grep -c '^shell kiosk-m.yaml:' "$KAS_CALLS" 2>/dev/null)" = 2 ] && [ "$(wc -l < "$KAS_CALLS")" = 2 ] && echo 0 || echo 1)" \
    "rc=$rc: $out; kas-run: $(cat "$KAS_CALLS" 2>/dev/null)"

echo
printf 'pass=%s fail=%s\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
