#!/usr/bin/env bash
# Unit test for kiosk-provision: the cleaned copies of the network files, the hostname read from
# the copy, and the /data guard.
#
#   meta-wisekiosk/recipes-core/kiosk-provision/kiosk-provision_test.sh
#
# Runs the SHIPPED script, meta-wisekiosk/recipes-core/kiosk-provision/files/kiosk-provision,
# on this host's own sh and sed, with its /boot/config, /run/kiosk, /data and /etc paths pointed
# into a scratch directory and the board's commands (mountpoint, hostname, kiosk-seed-config)
# replaced by stubs on PATH. The rewrite is checked: a path the script gains that the rewrite
# does not cover fails the run instead of reaching the host's real /etc.
#
# Every row starts with no /run/kiosk, so the script must create it, and writes its source files
# from explicit bytes. Every row also checks that the script leaves each file under /boot/config
# byte for byte as it found it.
#
# The harness runs with umask 022 and LC_ALL=C, as a systemd service does, and refuses to run as
# root: root reads a mode-000 file, and P5 would test nothing.
#
# TO WATCH THIS FAIL -- before trusting a green run: point $shipped at a scratch copy of the
# script with one change. Seeds, each run once:
#   * invert the /data guard on the machine-id seeding and the kiosk-seed-config call to
#     `! mountpoint -q /data`: "P9"
#   * clean in place, `sed -i ... /boot/config/$f`, so the source is rewritten: "P0"
#   * drop the removal of the partial copy after a failed sed: "P5"
#   * drop `umask 077`, so the copies are made under the default 022: "P2" (the three 0600 files)
#   * make /run/kiosk after `umask 077`, so it is 0700: "P2" (the directory)
#   * drop `-e "1s/^$bom//"`, so only the CR goes: "P1e"
#   * `s/\r//g` in place of `s/\r$//`: "P3"
#   * `s/$bom//` in place of `1s/^$bom//`: "P3"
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
# The rewrite reaches every /boot, /run, /data and /etc path the script's commands name; a comment
# names paths without reaching them.
if grep -n -E '(^|[^A-Za-z0-9_.-])/(boot|run|data|etc)(/| |$)' "$script" | grep -v -F "$scratch" | grep -v -E '^[0-9]+:[[:space:]]*#' > "$scratch/unrewritten"; then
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

site_files=(wpa_supplicant.conf hostname resolv.conf kiosk.conf)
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

# put FILE SOURCE EXPECTED -- writes FILE's source on the card and the bytes its copy must hold,
#   each from a printf %b string.
put() {
    printf '%b' "$2" > "$scratch/boot/config/$1"
    printf '%b' "$3" > "$scratch/expected/$1"
}

# put_lf -- the four files in LF form with no BOM, each copy expected equal to its source.
put_lf() {
    put wpa_supplicant.conf 'ctrl_interface=/var/run/wpa_supplicant\n' 'ctrl_interface=/var/run/wpa_supplicant\n'
    put hostname 'kiosk-7\n' 'kiosk-7\n'
    put resolv.conf 'nameserver 192.0.2.53\n' 'nameserver 192.0.2.53\n'
    put kiosk.conf '# kiosk settings\n' '# kiosk settings\n'
}

# put_bom_crlf -- the four files as a Windows editor saves them: a BOM and CRLF line ends.
put_bom_crlf() {
    put wpa_supplicant.conf '\xef\xbb\xbf# wifi\r\nkey_mgmt=NONE\r\n' '# wifi\nkey_mgmt=NONE\n'
    put hostname '\xef\xbb\xbfkiosk-7\r\n' 'kiosk-7\n'
    put resolv.conf '\xef\xbb\xbf# dns\r\nnameserver 192.0.2.53\r\n' '# dns\nnameserver 192.0.2.53\n'
    put kiosk.conf '\xef\xbb\xbf# kiosk\r\nRETRIES=3\r\n' '# kiosk\nRETRIES=3\n'
}

# put_bom_lf -- the four files with a BOM and LF line ends, as an editor saves them for a Unix file.
put_bom_lf() {
    put wpa_supplicant.conf '\xef\xbb\xbf# wifi\nkey_mgmt=NONE\n' '# wifi\nkey_mgmt=NONE\n'
    put hostname '\xef\xbb\xbfkiosk-7\n' 'kiosk-7\n'
    put resolv.conf '\xef\xbb\xbf# dns\nnameserver 192.0.2.53\n' '# dns\nnameserver 192.0.2.53\n'
    put kiosk.conf '\xef\xbb\xbf# kiosk\nRETRIES=3\n' '# kiosk\nRETRIES=3\n'
}

# put_crlf_no_final_newline -- the four files with CRLF line ends and a last line that ends in a
#   CR with no newline.
put_crlf_no_final_newline() {
    put wpa_supplicant.conf '# wifi\r\nkey_mgmt=NONE\r' '# wifi\nkey_mgmt=NONE'
    put hostname 'kiosk-7\r' 'kiosk-7'
    put resolv.conf '# dns\r\nnameserver 192.0.2.53\r' '# dns\nnameserver 192.0.2.53'
    put kiosk.conf '# kiosk\r\nRETRIES=3\r' '# kiosk\nRETRIES=3'
}

# put_stray_bytes -- the four files in LF form holding what only a leading BOM and a line-end CR
#   may lose: the BOM's bytes inside the first line and at the start of the second, and a CR
#   inside a line. Each copy is expected equal to its source.
put_stray_bytes() {
    local stray='ab\xef\xbb\xbfcd\n\xef\xbb\xbfx\ry\n'
    local name
    for name in "${site_files[@]}"; do
        put "$name" "$stray" "$stray"
    done
}

# setup MOUNTED -- a card with the four files in LF form, a rootfs machine-id, and /data
#   mounted (yes) or not (no).
setup() {
    rm -rf "${scratch:?}/boot" "${scratch:?}/data" "${scratch:?}/etc" "${scratch:?}/run" \
        "${scratch:?}/expected" "${scratch:?}/data.mounted" "${scratch:?}/hostname.log" "${scratch:?}/seed.log"
    mkdir -p "$scratch/boot/config" "$scratch/data" "$scratch/etc" "$scratch/expected"
    put_lf
    printf 'abc123\n' > "$scratch/etc/machine-id"
    [ "$1" = yes ] && touch "$scratch/data.mounted"
}

# run_and_expect_sources_unchanged ROW [UNREADABLE] -- runs the script and checks P0, that it left every source as it found it.
#   UNREADABLE names a source made mode 000 for the run: its hash is taken before, its mode is read
#   into $unreadable_mode and restored to 0644 after, and the hash is taken again.
run_and_expect_sources_unchanged() {
    local sources_before sources_after
    sources_before=$(sha256sum "$scratch"/boot/config/*)
    [ -z "${2:-}" ] || chmod 000 "$scratch/boot/config/$2"
    PATH="$scratch/bin:$PATH" sh "$script" > "$scratch/out" 2>&1
    rc=$?
    if [ -n "${2:-}" ]; then
        unreadable_mode=$(stat -c %03a "$scratch/boot/config/$2")
        chmod 0644 "$scratch/boot/config/$2"
    fi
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

# mode_of PATH -- PATH's octal mode, "absent" when it does not exist.
mode_of() {
    if [ -e "$1" ]; then
        stat -c %03a "$1"
    else
        echo absent
    fi
}

# copy_state FILE -- "equal" when /run/kiosk/FILE holds the bytes put expected, "differ" when it
#   holds others, "absent" when there is none.
copy_state() {
    local copy=$scratch/run/kiosk/$1
    if [ ! -e "$copy" ]; then
        echo absent
    elif cmp -s "$copy" "$scratch/expected/$1"; then
        echo equal
    else
        echo differ
    fi
}

# expect_copies ROW FILE... -- each named copy holds exactly the bytes put expected.
expect_copies() {
    local row=$1 name
    shift
    for name in "$@"; do
        expect "$row: $name copy" "$(copy_state "$name")" equal
    done
}

# expect_modes ROW -- the copies' modes, and the directory's.
expect_modes() {
    expect "$1: /run/kiosk mode" "$(mode_of "$scratch/run/kiosk")" 755
    expect "$1: resolv.conf copy mode" "$(mode_of "$scratch/run/kiosk/resolv.conf")" 644
    expect "$1: wpa_supplicant.conf copy mode" "$(mode_of "$scratch/run/kiosk/wpa_supplicant.conf")" 600
    expect "$1: hostname copy mode" "$(mode_of "$scratch/run/kiosk/hostname")" 600
    expect "$1: kiosk.conf copy mode" "$(mode_of "$scratch/run/kiosk/kiosk.conf")" 600
}

setup no
run_and_expect_sources_unchanged "P8 /data not mounted"
expect "P8 /data not mounted: exit code" "$rc" 0
expect_copies "P8 /data not mounted" "${site_files[@]}"
expect "P8 /data not mounted: hostname applied to the kernel" "$(content_of "$scratch/hostname.log")" "kiosk-7"
expect "P8 /data not mounted: hostname written to /etc/hostname" "$(content_of "$scratch/etc/hostname")" "kiosk-7"
expect "P8 /data not mounted: kiosk-seed-config calls" "$(lines_in "$scratch/seed.log")" 0
expect "P8 /data not mounted: /data machine-id" "$(content_of "$scratch/data/etc/machine-id")" absent

setup yes
run_and_expect_sources_unchanged "P9 /data mounted"
expect "P9 /data mounted: kiosk-seed-config calls" "$(lines_in "$scratch/seed.log")" 1
expect "P9 /data mounted: /data machine-id seeded from the rootfs" "$(content_of "$scratch/data/etc/machine-id")" abc123

setup yes
put_bom_crlf
run_and_expect_sources_unchanged "P1a/P2/P6 BOM and CRLF"
expect_copies "P1a BOM and CRLF" "${site_files[@]}"
expect_modes "P2 modes"
expect "P6 hostname from the copy: hostname applied to the kernel" "$(content_of "$scratch/hostname.log")" "kiosk-7"
expect "P6 hostname from the copy: hostname written to /etc/hostname" "$(content_of "$scratch/etc/hostname")" "kiosk-7"

setup yes
put_bom_lf
run_and_expect_sources_unchanged "P1e BOM and LF"
expect_copies "P1e BOM and LF" "${site_files[@]}"

setup yes
put_crlf_no_final_newline
run_and_expect_sources_unchanged "P1d CRLF, last line ends in CR"
expect_copies "P1d CRLF, last line ends in CR" "${site_files[@]}"

setup yes
put_stray_bytes
run_and_expect_sources_unchanged "P3 stray BOM bytes and CRs"
expect_copies "P3 stray BOM bytes and CRs" "${site_files[@]}"

setup yes
rm "$scratch/boot/config/kiosk.conf" "$scratch/expected/kiosk.conf"
run_and_expect_sources_unchanged "P4 kiosk.conf absent"
expect_copies "P4 kiosk.conf absent" wpa_supplicant.conf hostname resolv.conf
expect "P4 kiosk.conf absent: kiosk.conf copy" "$(copy_state kiosk.conf)" absent
expect "P4 kiosk.conf absent: MISSING report lines" \
    "$(grep -c -x -F "kiosk-provision: MISSING $scratch/boot/config/kiosk.conf" "$scratch/out")" 1

setup yes
run_and_expect_sources_unchanged "P4 kiosk.conf present"
rm "$scratch/boot/config/kiosk.conf" "$scratch/expected/kiosk.conf"
run_and_expect_sources_unchanged "P4 kiosk.conf deleted after a run"
expect "P4 kiosk.conf deleted after a run: kiosk.conf copy" "$(content_of "$scratch/run/kiosk/kiosk.conf")" absent
expect_copies "P4 kiosk.conf deleted after a run" wpa_supplicant.conf hostname resolv.conf

setup yes
put_bom_crlf
run_and_expect_sources_unchanged "P5 resolv.conf unreadable" resolv.conf
expect "P5 resolv.conf unreadable: exit code" "$rc" 0
expect "P5 resolv.conf unreadable: resolv.conf copy" "$(copy_state resolv.conf)" absent
expect "P5 resolv.conf unreadable: could-not-clean lines" \
    "$(grep -c -x -F "kiosk-provision: could not clean resolv.conf" "$scratch/out")" 1
expect_copies "P5 resolv.conf unreadable" wpa_supplicant.conf hostname kiosk.conf
expect "P5 resolv.conf unreadable: source mode" "$unreadable_mode" 000
expect "P5 resolv.conf unreadable: MISSING report says ok" \
    "$(grep -c -x -F "kiosk-provision: ok      $scratch/boot/config/resolv.conf" "$scratch/out")" 1

setup yes
put_bom_crlf
run_and_expect_sources_unchanged "P7 first run"
run_and_expect_sources_unchanged "P7 second run"
expect "P7 second run: exit code" "$rc" 0
expect_copies "P7 second run" "${site_files[@]}"
expect_modes "P7 second run"

echo "pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
