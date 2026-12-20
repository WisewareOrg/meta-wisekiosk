#!/usr/bin/env bash
# Unit test for kiosk-provision's /data guard and the files it applies.
#
#   meta-wisekiosk/recipes-core/kiosk-provision/kiosk-provision_test.sh
#
# Runs the SHIPPED script, meta-wisekiosk/recipes-core/kiosk-provision/files/kiosk-provision,
# on this host's own sh, with its /boot/config, /run/kiosk, /data and /etc paths pointed into a
# scratch directory and the board's commands (mountpoint, hostname, kiosk-seed-config) replaced by
# stubs on PATH. The rewrite is checked: a path the script gains that the rewrite does not cover
# fails the run instead of reaching the host's real /etc.
#
# Every row also checks that the script leaves each file under /boot/config byte for byte as it
# found it.
#
# The harness runs with umask 022 and LC_ALL=C, as a systemd service does, and refuses to run as
# root.
#
# TO WATCH THIS FAIL -- before trusting a green run: point $shipped at a scratch copy of the
# script with one change. Seeds, each run once:
#   * invert the /data guard on the machine-id seeding and the kiosk-seed-config call to
#     `! mountpoint -q /data`: "P9"
#
# Exit: 0 every row passed; 1 a row failed or the script's paths changed.
set -u
umask 022
export LC_ALL=C

if [ "$(id -u)" -eq 0 ]; then
    echo "harness fault: run as a non-root user"
    exit 1
fi

root=$(cd "$(dirname "$0")/../../.." && pwd)
shipped=$root/meta-wisekiosk/recipes-core/kiosk-provision/files/kiosk-provision
scratch=$(mktemp -d)
trap 'rm -rf "${scratch:?}"' EXIT

script=$scratch/kiosk-provision
sed -e "s|/boot/config|$scratch/boot/config|g" -e "s|/run/kiosk|$scratch/run/kiosk|g" \
    -e "s|/data|$scratch/data|g" -e "s|\([^A-Za-z0-9_/.-]\)/etc/|\1$scratch/etc/|g" \
    "$shipped" > "$script"
# The rewrite reaches every /boot, /run, /data and /etc path the script names.
if grep -n -E '(^|[^A-Za-z0-9_.-])/(boot|run|data|etc)(/| |$)' "$script" | grep -v -F "$scratch" > "$scratch/unrewritten"; then
    echo "FAIL the script names a /boot, /run, /data or /etc path the rewrite does not cover:"
    cat "$scratch/unrewritten"
    exit 1
fi

mkdir -p "$scratch/bin"
cat > "$scratch/bin/mountpoint" <<EOF
#!/bin/sh
[ -e "$scratch/data.mounted" ]
EOF
cat > "$scratch/bin/hostname" <<EOF
#!/bin/sh
echo "\$*" >> "$scratch/hostname.log"
EOF
cat > "$scratch/bin/kiosk-seed-config" <<EOF
#!/bin/sh
echo called >> "$scratch/seed.log"
EOF
chmod +x "$scratch/bin/"*

pass=0
fail=0

# expect NAME GOT WANT -- one assertion, one failure meaning.
expect() {
    if [ "$2" = "$3" ]; then
        pass=$((pass + 1))
    else
        fail=$((fail + 1))
        echo "FAIL $1: got '$2'; want '$3'"
    fi
}

# setup MOUNTED -- a card with the four files in LF form, a rootfs machine-id, and /data
#   mounted (yes) or not (no).
setup() {
    rm -rf "${scratch:?}/boot" "${scratch:?}/data" "${scratch:?}/etc" "${scratch:?}/run" \
        "${scratch:?}/data.mounted" "${scratch:?}/hostname.log" "${scratch:?}/seed.log"
    mkdir -p "$scratch/boot/config" "$scratch/data" "$scratch/etc"
    printf 'ctrl_interface=/var/run/wpa_supplicant\n' > "$scratch/boot/config/wpa_supplicant.conf"
    printf 'kiosk-7\n' > "$scratch/boot/config/hostname"
    printf 'nameserver 192.0.2.53\n' > "$scratch/boot/config/resolv.conf"
    printf '# kiosk settings\n' > "$scratch/boot/config/kiosk.conf"
    printf 'abc123\n' > "$scratch/etc/machine-id"
    [ "$1" = yes ] && touch "$scratch/data.mounted"
}

# run ROW -- runs the script and checks P0, that it left every source as it found it.
run() {
    local sources_before sources_after
    sources_before=$(sha256sum "$scratch"/boot/config/*)
    PATH="$scratch/bin:$PATH" sh "$script" > "$scratch/out" 2>&1
    rc=$?
    sources_after=$(sha256sum "$scratch"/boot/config/*)
    expect "$1: P0 sources unchanged" "$sources_after" "$sources_before"
}

# lines_in FILE -- how many lines FILE holds, 0 when it does not exist.
lines_in() {
    if [ -e "$1" ]; then
        wc -l < "$1" | tr -d ' '
    else
        echo 0
    fi
}

# content_of FILE -- FILE's content, "absent" when it does not exist.
content_of() {
    if [ -e "$1" ]; then
        cat "$1"
    else
        echo absent
    fi
}

setup no
run "P8 /data not mounted"
expect "P8 /data not mounted: exit code" "$rc" 0
expect "P8 /data not mounted: hostname applied to the kernel" "$(content_of "$scratch/hostname.log")" "kiosk-7"
expect "P8 /data not mounted: hostname written to /etc/hostname" "$(content_of "$scratch/etc/hostname")" "kiosk-7"
expect "P8 /data not mounted: kiosk-seed-config calls" "$(lines_in "$scratch/seed.log")" 0
expect "P8 /data not mounted: /data machine-id" "$(content_of "$scratch/data/etc/machine-id")" absent

setup yes
run "P9 /data mounted"
expect "P9 /data mounted: kiosk-seed-config calls" "$(lines_in "$scratch/seed.log")" 1
expect "P9 /data mounted: /data machine-id seeded from the rootfs" "$(content_of "$scratch/data/etc/machine-id")" abc123

echo "pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
