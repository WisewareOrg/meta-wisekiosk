#!/usr/bin/env bash
# Unit test for kiosk-netcheck's restart and proof decisions.
#
#   meta-wisekiosk/recipes-core/kiosk-netcheck/kiosk-netcheck_test.sh
#
# Runs the SHIPPED script, meta-wisekiosk/recipes-core/kiosk-netcheck/files/kiosk-netcheck, and the
# SHIPPED slot library it sources, files/kiosk-slots.sh, with only their /data, /proc and library
# paths pointed into a scratch directory, and the board's commands (rauc, ip, ping, sleep,
# fw_printenv, systemctl) replaced by mocks on PATH. The rewrite is checked: a path either file gains
# that the rewrite does not cover fails the run instead of reaching the host's real /data.
#
# Each case pins whether the boot restarts, what it exits with, what proof it leaves, and the
# recovery-restart count it leaves.
#
# TO WATCH THIS FAIL -- before trusting a green run: point $shipped at a scratch copy of the
# script with one condition removed. Seeds, each run once:
#   * drop `! proven "$booted_name" "$booted_hash"` from the restart: "no-LAN, booted proven"
#   * replace `proven "$fallback" "$fallback_hash"` with `true`: "no-LAN, fallback unproven"
#   * replace the /proc/mounts check with `true`: "LAN, /data not mounted"
#   * change the awk `$3` to `$2`: every "LAN" row, since the ping stub answers only the route's gateway
#   * add `[ -n "$gw" ] || exit 0` after the route read: "no-LAN, no default route"
#   * set `IFACE=eth0`: every "LAN" row, since the ip stub answers only for wlan0
#   * drop the `clear_restarts` call: "LAN: restart count cleared"
#   * call `clear_restarts` on every path (above the LAN check): "no-LAN: restart count kept"
#
# Exit: 0 every case passed; 1 a case failed or the script's paths changed.
set -u

root=$(cd "$(dirname "$0")/../../.." && pwd)
files=$root/meta-wisekiosk/recipes-core/kiosk-netcheck/files
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

script=$scratch/kiosk-netcheck
library=$scratch/usr/lib/kiosk-netcheck/kiosk-slots.sh
mkdir -p "$(dirname "$library")"
board_to_scratch() {
    sed -e "s|/data/|$scratch/data/|g" -e "s|/data |$scratch/data |g" \
        -e "s|/proc/uptime|$scratch/uptime|g" -e "s|/proc/mounts|$scratch/mounts|g" \
        -e "s|/usr/lib/kiosk-netcheck/|$scratch/usr/lib/kiosk-netcheck/|g" "$1" > "$2"
}
board_to_scratch "$files/kiosk-netcheck" "$script" || exit 1
board_to_scratch "$files/kiosk-slots.sh" "$library" || exit 1
# The rewrite reaches every /data, /proc and library path the script and the library name.
if grep -h -n -E '(^|[^a-z])/(data|proc|usr/lib/kiosk-netcheck)[/ ]' "$script" "$library" |
    grep -v -F "$scratch" > "$scratch/unrewritten"; then
    echo "FAIL the script or the library names a /data, /proc or library path the rewrite does not cover:"
    cat "$scratch/unrewritten"
    exit 1
fi

mkdir -p "$scratch/bin"
cat > "$scratch/bin/rauc" <<EOF
#!/bin/sh
[ -e "$scratch/rauc.fails" ] && exit 1
cat "$scratch/rauc.out"
EOF
cat > "$scratch/bin/ip" <<EOF
#!/bin/sh
[ "\$*" = "route show default dev wlan0" ] && [ -e "$scratch/route" ] && echo "default via 192.0.2.1 dev wlan0"
exit 0
EOF
cat > "$scratch/bin/ping" <<EOF
#!/bin/sh
for last; do :; done
[ -e "$scratch/lan" ] && [ "\$last" = 192.0.2.1 ]
EOF
cat > "$scratch/bin/sleep" <<EOF
#!/bin/sh
echo "\$(( \$(cut -d. -f1 "$scratch/uptime") + \$1 )).00 50.00" > "$scratch/uptime"
EOF
cat > "$scratch/bin/fw_printenv" <<'EOF'
#!/bin/sh
echo "BOOT_ORDER=B A"
EOF
cat > "$scratch/bin/systemctl" <<EOF
#!/bin/sh
echo "\$*" >> "$scratch/systemctl.log"
EOF
chmod +x "$scratch/bin/"*

pass=0
fail=0

# setup NET MOUNTED BOOTED_HASH BOOTED_PROOF FALLBACK_STATUS FALLBACK_HASH FALLBACK_PROOF RAUC COUNT
#   NET is up (default route, gateway answers), silent (default route, gateway silent) or none
#   (no default route); MOUNTED and RAUC are yes/no; a proof or COUNT of "-" is no file. The booted slot is A.
setup() {
    rm -rf "$scratch/data" "$scratch/route" "$scratch/lan" "$scratch/rauc.fails" "$scratch/systemctl.log"
    mkdir -p "$scratch/data/kiosk-netcheck"
    echo "100.00 50.00" > "$scratch/uptime"
    [ "$1" = none ] || touch "$scratch/route"
    [ "$1" = up ] && touch "$scratch/lan"
    if [ "$2" = yes ]; then
        echo "/dev/mmcblk0p4 $scratch/data ext4 rw 0 0" > "$scratch/mounts"
    else
        echo "/dev/root / ext4 rw 0 0" > "$scratch/mounts"
    fi
    [ "$4" = - ] || printf '%s\n' "$4" > "$scratch/data/kiosk-netcheck/reached.A"
    [ "$7" = - ] || printf '%s\n' "$7" > "$scratch/data/kiosk-netcheck/reached.B"
    [ "$8" = yes ] || touch "$scratch/rauc.fails"
    [ "$9" = - ] || printf '%s\n' "$9" > "$scratch/data/kiosk-netcheck/wifi-restarts"
    cat > "$scratch/rauc.out" <<EOF
RAUC_SLOTS='1 2'
RAUC_SLOT_STATE_1='booted'
RAUC_SLOT_BOOT_STATUS_1='good'
RAUC_SLOT_BOOTNAME_1='A'
RAUC_SLOT_STATUS_BUNDLE_HASH_1='$3'
RAUC_SLOT_STATE_2='inactive'
RAUC_SLOT_BOOT_STATUS_2='$5'
RAUC_SLOT_BOOTNAME_2='B'
RAUC_SLOT_STATUS_BUNDLE_HASH_2='$6'
EOF
}

# check NAME EXIT RESTARTS PROOF_A COUNT -- runs the script and compares its exit code, whether it
#   asked systemctl to reboot (yes/no), and slot A's proof and the restart count afterwards ("-" for none).
check() {
    local name=$1 want_rc=$2 want_restart=$3 want_proof=$4 want_count=$5 rc restarted proof count
    PATH="$scratch/bin:$PATH" sh "$script" > "$scratch/out" 2>&1
    rc=$?
    restarted=no
    grep -q reboot "$scratch/systemctl.log" 2> /dev/null && restarted=yes
    proof=-
    [ -e "$scratch/data/kiosk-netcheck/reached.A" ] && proof=$(cat "$scratch/data/kiosk-netcheck/reached.A")
    count=-
    [ -e "$scratch/data/kiosk-netcheck/wifi-restarts" ] && count=$(cat "$scratch/data/kiosk-netcheck/wifi-restarts")
    if [ "$rc" = "$want_rc" ] && [ "$restarted" = "$want_restart" ] && [ "$proof" = "$want_proof" ] &&
        [ "$count" = "$want_count" ]; then
        pass=$((pass + 1))
    else
        fail=$((fail + 1))
        echo "FAIL $name: exit $rc restart $restarted proof $proof count $count;" \
            "want exit $want_rc restart $want_restart proof $want_proof count $want_count"
        sed 's/^/    /' "$scratch/out"
    fi
}

#     NET    MOUNTED A-HASH A-PROOF B-STATUS B-HASH B-PROOF RAUC COUNT
setup up     yes  hA     -       good     hB     hB      yes  -; check "LAN, booted unproven: proof written" 0 no hA -
setup up     yes  hA     hA      good     hB     hB      yes  -; check "LAN, booted proven: proof kept" 0 no hA -
setup up     yes  hA     old     good     hB     hB      yes  -; check "LAN, stale proof: proof replaced" 0 no hA -
setup up     yes  hA     -       good     hB     hB      no   -; check "LAN, rauc unreadable: nothing recorded" 0 no - -
setup up     no   hA     -       good     hB     hB      yes  -; check "LAN, /data not mounted: nothing recorded" 0 no - -
setup silent yes  hA     -       good     hB     hB      yes  -; check "no-LAN, booted unproven, fallback proven: restart" 1 yes - -
setup silent yes  hA     hA      good     hB     hB      yes  -; check "no-LAN, booted proven: withhold, no restart" 1 no hA -
setup silent yes  hA     -       good     hB     -       yes  -; check "no-LAN, fallback unproven: withhold, no restart" 1 no - -
setup silent yes  hA     -       good     hB     hB      no   -; check "no-LAN, rauc unreadable: mark good, no restart" 0 no - -
setup silent yes  hA     -       bad      hB     hB      yes  -; check "no-LAN, no good fallback: mark good, no restart" 0 no - -
setup none   yes  hA     -       good     hB     hB      yes  -; check "no-LAN, no default route, booted unproven, fallback proven: restart" 1 yes - -
setup up     yes  hA     hA      good     hB     hB      yes  3; check "LAN: restart count cleared" 0 no hA -
setup silent yes  hA     -       bad      hB     hB      yes  3; check "no-LAN: restart count kept" 0 no - 3

echo "pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
