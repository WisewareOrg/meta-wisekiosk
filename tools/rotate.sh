#!/usr/bin/env bash
# Rotate the RAUC signing key: generate the new pair, build the two bundles, install them on one board.
#
#   tools/rotate.sh keygen <outdir> [common-name]
#   OLD_KEYDIR=<dir> MACHINE=<machine> tools/rotate.sh build <new-keydir> [kas-config]
#   tools/rotate.sh run <board> <new-keydir>
#
# keygen   writes signing.key.pem and signing.cert.pem under <outdir>, refused if it already holds one.
#          The CN is "WiseKiosk Signing Key <outdir's name without a leading kiosk->" unless given.
# build    holds the builder's place `build`, builds in its tree, and writes
#          build/rotation/new-signed.raucb (new keyring, signed by the new key) and
#          build/rotation/transition.raucb (the same rootfs, signed by the old key held in OLD_KEYDIR);
#          kas-config defaults to kiosk-zero-w.yaml. It fails unless the built rootfs bakes the new cert.
# run      installs the transition bundle on the board's inactive slot and reboots, then the new-signed
#          bundle on the other slot and reboots. After each phase the board must be on the other slot
#          and its keyring must be exactly the new certificate. <board> is the board's place; a device
#          that already trusts the new key skips phase 1.
#
# build and run validate their arguments, then `exec` into `bench exec`, which holds the place for the
# whole step and runs the internal steps build-held and run-held there; `uv` must be on PATH. A run
# stopped by a signal (INT, TERM) stops the install it started and releases the place, which can leave
# the board mid-install; running `rotate run` again resumes.
#
# Exit: 0 done; 2 bad usage; 1 any refusal or failure.
set -euo pipefail

usage() {
    echo "usage: rotate.sh keygen <outdir> [common-name]" >&2
    echo "       rotate.sh build <new-keydir> [kas-config]   (OLD_KEYDIR and MACHINE set)" >&2
    echo "       rotate.sh run <board> <new-keydir>" >&2
    exit 2
}

cd "$(dirname "$0")/.."

fingerprint() { openssl x509 -noout -fingerprint -sha256 | sed 's/.*=//'; }

cmd_keygen() {
    [ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
    local outdir=$1 name key cert cn fp
    name=$(basename "$outdir")
    cn=${2:-"WiseKiosk Signing Key ${name#kiosk-}"}
    key="$outdir/signing.key.pem"
    cert="$outdir/signing.cert.pem"

    if [ -e "$key" ] || [ -e "$cert" ]; then
        echo "refusing to overwrite existing key material in $outdir" >&2
        echo "  ($key / $cert) -- rotate into a fresh directory instead" >&2
        exit 1
    fi

    mkdir -p "$outdir"
    chmod 700 "$outdir"
    openssl req -x509 -newkey rsa:4096 -nodes \
        -keyout "$key" -out "$cert" \
        -days 3650 -sha256 \
        -subj "/CN=$cn/O=WiseKiosk/C=US" >/dev/null 2>&1
    chmod 600 "$key"
    chmod 644 "$cert"

    fp=$(fingerprint < "$cert")
    echo "generated RAUC signing pair:"
    echo "  key  : $key"
    echo "  cert : $cert"
    echo "  CN   : $cn"
    echo "  sha256 fingerprint: $fp"
}

# $1 out-file  $2 signing-key filename  $3 signing-cert filename; the baked keyring is always the
# new cert. kas applies local_conf_header blocks in key order, so zz- sorts this one last.
gen_override() {
    cat > "$1" <<YAML
header:
  version: 20
local_conf_header:
  zz-rauc-rotation: |
    AUTONOMOS_RAUC_KEY_DIR = "\${TOPDIR}/rotation/keydir"
    AUTONOMOS_RAUC_KEY_FILE = "$2"
    AUTONOMOS_RAUC_CERT_FILE = "$3"
    AUTONOMOS_RAUC_KEYRING_FILE = "signing.cert.pem"
YAML
}

cmd_build() {
    [ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
    local new_keydir=$1 kconfig=${2:-kiosk-zero-w.yaml}
    check_build_inputs "$new_keydir"
    export OLD_KEYDIR
    OLD_KEYDIR=$(realpath -- "$OLD_KEYDIR")
    exec uv run --locked bench exec build -- tools/rotate.sh build-held "$(realpath -- "$new_keydir")" "$kconfig" "$PWD/build/rotation"
}

check_build_inputs() {
    local new_keydir=$1
    if [ -z "${OLD_KEYDIR:-}" ] || [ -z "${MACHINE:-}" ]; then
        echo "OLD_KEYDIR and MACHINE must be set -- run 'just rotate build <new-keydir>'" >&2
        exit 1
    fi
    local old_key="$OLD_KEYDIR/signing.key.pem" old_cert="$OLD_KEYDIR/signing.cert.pem"

    test -f "$new_keydir/signing.key.pem"  || { echo "no signing.key.pem in $new_keydir" >&2; exit 1; }
    test -f "$new_keydir/signing.cert.pem" || { echo "no signing.cert.pem in $new_keydir" >&2; exit 1; }
    test -f "$old_key"  || { echo "current fleet key not found ($old_key) -- set OLD_KEYDIR" >&2; exit 1; }
    test -f "$old_cert" || { echo "current fleet cert not found ($old_cert) -- set OLD_KEYDIR" >&2; exit 1; }

    if [ "$(realpath -- "$new_keydir")" = "$(realpath -- "$OLD_KEYDIR")" ]; then
        echo "refusing: new keydir and old keydir are the same directory" >&2
        echo "  both resolve to $(realpath -- "$new_keydir")" >&2
        echo "a rotation needs a NEW key -- generate one with 'just rotate keygen <outdir>'," >&2
        echo "then 'just rotate build <outdir>'." >&2
        exit 1
    fi
}

# build-held <new-keydir> <kconfig> <out>: runs in the builder's tree under the build hold; <new-keydir> and
# <out> are absolute, <out> being the caller's build/rotation. The bundles reach <out> only once the baked
# keyring is verified.
cmd_build_held() {
    [ "$#" -eq 3 ] || usage
    local new_keydir=$1 kconfig=$2 dest=$3
    local old_key="$OLD_KEYDIR/signing.key.pem" old_cert="$OLD_KEYDIR/signing.cert.pem"
    local deploy="build/tmp-$MACHINE/deploy/images/$MACHINE"
    local bundle_link="$deploy/update-bundle-$MACHINE.raucb"
    local rootfs="$deploy/core-image-base-$MACHINE.rootfs.ext4"

    local out=build/rotation stage=build/rotation/keydir
    mkdir -p "$stage"
    chmod 700 "$stage"
    install -m600 "$new_keydir/signing.key.pem"  "$stage/signing.key.pem"
    install -m644 "$new_keydir/signing.cert.pem" "$stage/signing.cert.pem"
    install -m600 "$old_key"  "$stage/old.key.pem"
    install -m644 "$old_cert" "$stage/old.cert.pem"

    echo "== build A: end-state bundle (new keyring, NEW-signed)"
    gen_override "$out/override-endstate.yaml" signing.key.pem signing.cert.pem
    tools/kas-run.sh shell "$kconfig:$out/override-endstate.yaml" -c "bitbake update-bundle"
    test -f "$bundle_link" || { echo "build A produced no bundle at $bundle_link" >&2; exit 1; }
    cp -L "$bundle_link" "$out/new-signed.raucb"

    echo "== build B: transition bundle (new keyring, OLD-signed)"
    gen_override "$out/override-transition.yaml" old.key.pem old.cert.pem
    tools/kas-run.sh shell "$kconfig:$out/override-transition.yaml" -c "bitbake update-bundle"
    test -f "$bundle_link" || { echo "build B produced no bundle at $bundle_link" >&2; exit 1; }
    cp -L "$bundle_link" "$out/transition.raucb"

    local new_fp baked_fp
    new_fp=$(fingerprint < "$stage/signing.cert.pem")
    command -v debugfs >/dev/null 2>&1 || { echo "FAIL: debugfs missing -- cannot check the baked keyring" >&2; exit 1; }
    test -f "$rootfs" || { echo "FAIL: no rootfs at $rootfs -- cannot check the baked keyring" >&2; exit 1; }
    baked_fp=$(debugfs -R "cat /etc/rauc/keyring.pem" "$rootfs" 2>/dev/null | fingerprint 2>/dev/null) || baked_fp=
    if [ "$baked_fp" != "$new_fp" ]; then
        echo "FAIL: rootfs keyring is ${baked_fp:-unreadable}, expected new cert $new_fp" >&2
        echo "the key override did not apply -- do NOT deploy these bundles." >&2
        exit 1
    fi
    echo "verified: rootfs keyring == new cert ($baked_fp)"

    mkdir -p "$dest"
    cp -f "$out/new-signed.raucb" "$out/transition.raucb" "$dest/"
    echo
    echo "built:"
    echo "  $dest/new-signed.raucb   (NEW-signed; the end state)"
    echo "  $dest/transition.raucb   (OLD-signed; install first on an old-key device)"
    echo "next: just rotate run <board> $new_keydir"
}

ssh=tools/kiosk-ssh.sh
install_child=""

# keyring_of <place>: print "<fingerprint> <certificate count>" of the keyring baked into the booted slot.
keyring_of() {
    local pem fp count
    pem=$("$ssh" "$1" 'cat /etc/rauc/keyring.pem') || return 1
    fp=$(fingerprint <<< "$pem") || return 1
    count=$(grep -c "BEGIN CERTIFICATE" <<< "$pem" || true)
    echo "$fp $count"
}

boot_slot() { "$ssh" "$1" 'rauc status --output-format=shell' | sed -n "s/^RAUC_SYSTEM_BOOTED_BOOTNAME='\(.*\)'/\1/p"; }

pin_clock() { "$ssh" "$1" "date -u -s '$(date -u '+%Y-%m-%d %H:%M:%S')'" >/dev/null; }

reboot_and_wait() {
    local place=$1 boot_id='cat /proc/sys/kernel/random/boot_id' before now t0
    before=$("$ssh" "$place" "$boot_id" 2>/dev/null) || before=
    t0=$(date +%s)
    "$ssh" "$place" 'systemctl reboot' >/dev/null 2>&1 || true
    while :; do
        now=$("$ssh" "$place" "$boot_id" 2>/dev/null) || now=
        [ -n "$now" ] && [ "$now" != "$before" ] && break
        if [ $(($(date +%s) - t0)) -gt 300 ]; then
            echo "!! $place did not come back in 300s" >&2
            exit 1
        fi
        sleep 5
    done
    echo "back after $(($(date +%s) - t0))s"
}

# install_bundle <place> <bundle>: the install runs in the background so the EXIT trap can stop it
# when the run is interrupted.
install_bundle() {
    local rc=0
    tools/kiosk-install.sh "$1" "$2" &
    install_child=$!
    wait "$install_child" || rc=$?
    install_child=""
    return "$rc"
}

# require_new_keyring <place> <new-fingerprint>
require_new_keyring() {
    local kr fp count
    kr=$(keyring_of "$1") || exit 1
    fp=${kr% *} count=${kr#* }
    if [ "$fp" != "$2" ] || [ "$count" != 1 ]; then
        echo "!! the keyring on $1 is $fp with $count certificate(s); want exactly $2." >&2
        echo "!! recover with: just kiosk-rollback $1, then tools/kiosk-ssh.sh $1 'systemctl reboot'" >&2
        exit 1
    fi
}

cleanup() {
    if [ -n "$install_child" ]; then
        kill "$install_child" 2>/dev/null || true
        wait "$install_child" 2>/dev/null || true
    fi
}

cmd_run() {
    [ "$#" -eq 2 ] || usage
    local board=$1 new_keydir=$2
    local bundles=$PWD/build/rotation

    test -f "$new_keydir/signing.cert.pem" || { echo "no signing.cert.pem in $new_keydir" >&2; exit 1; }
    test -f "$bundles/transition.raucb" || { echo "missing $bundles/transition.raucb -- run: just rotate build <new-keydir>" >&2; exit 1; }
    test -f "$bundles/new-signed.raucb" || { echo "missing $bundles/new-signed.raucb -- run: just rotate build <new-keydir>" >&2; exit 1; }
    exec uv run --locked bench exec "$board" -- tools/rotate.sh run-held "$board" "$(realpath -- "$new_keydir")" "$bundles"
}

# run-held <board> <new-keydir> <bundle-dir>: runs in the board's tree under its hold; the paths are absolute.
cmd_run_held() {
    [ "$#" -eq 3 ] || usage
    local place=$1 new_keydir=$2 bundles=$3
    local transition=$bundles/transition.raucb end_state=$bundles/new-signed.raucb
    local new_fp kr cur_fp slot0 slot1 slot2 preslot

    new_fp=$(fingerprint < "$new_keydir/signing.cert.pem")
    trap cleanup EXIT

    "$ssh" "$place" true 2>/dev/null || { echo "cannot reach $place through tools/kiosk-ssh.sh" >&2; exit 1; }

    kr=$(keyring_of "$place")
    cur_fp=${kr% *}
    slot0=$(boot_slot "$place")
    echo "device $place: booted slot ${slot0:-?}, trusts $cur_fp"
    echo "target new fp    : $new_fp"

    if [ "$cur_fp" = "$new_fp" ]; then
        require_new_keyring "$place" "$new_fp"
        echo "device already trusts the new key on the booted slot; skipping phase 1"
    else
        echo "=== phase 1: transition bundle (new keyring, OLD-signed) -> inactive slot"
        pin_clock "$place"
        install_bundle "$place" "$transition"
        reboot_and_wait "$place"
        slot1=$(boot_slot "$place")
        if [ -z "$slot1" ] || [ "$slot1" = "$slot0" ]; then
            echo "!! transition slot did not boot: device is back on slot ${slot0:-?} (still trusts the old key)." >&2
            echo "!! U-Boot rolled back on its own; the device is safe and bootable. Investigate the" >&2
            echo "!! transition bundle -- do NOT force the failed slot." >&2
            exit 1
        fi
        require_new_keyring "$place" "$new_fp"
        echo "phase 1 OK: slot ${slot0:-?} -> $slot1, device now trusts the new key ($new_fp)"
    fi

    echo "=== phase 2: end-state bundle (new keyring, NEW-signed) -> the other slot"
    preslot=$(boot_slot "$place")
    pin_clock "$place"
    install_bundle "$place" "$end_state"
    reboot_and_wait "$place"
    slot2=$(boot_slot "$place")
    if [ -z "$slot2" ] || [ "$slot2" = "$preslot" ]; then
        echo "!! end-state slot did not boot: device rolled back to slot ${preslot:-?} (trusts the new key)." >&2
        echo "!! the device is safe, but the SECOND slot was never confirmed on the new key -- do NOT" >&2
        echo "!! retire the old key yet. Investigate the end-state bundle and re-run 'just rotate run'." >&2
        exit 1
    fi
    require_new_keyring "$place" "$new_fp"
    echo "rotation complete on $place: booted slot $slot2, both slots trust the new key ($new_fp)"
    echo "the old key is now retired on this device."
}

case "${1:-}" in
    keygen) shift; cmd_keygen "$@" ;;
    build)  shift; cmd_build "$@" ;;
    build-held) shift; cmd_build_held "$@" ;;
    run)    shift; cmd_run "$@" ;;
    run-held) shift; cmd_run_held "$@" ;;
    *)      usage ;;
esac
