# Unit test for kiosk-netcheck's restart and proof decisions.
#
#   bats meta-wisekiosk/recipes-core/kiosk-netcheck/kiosk-netcheck_test.bats
#
# Runs the SHIPPED script, meta-wisekiosk/recipes-core/kiosk-netcheck/files/kiosk-netcheck,
# with only its /data and /proc paths pointed into a scratch directory, and the board's
# commands (rauc, ip, ping, sleep, fw_printenv, systemctl) replaced by mocks on PATH. The rewrite is
# checked: a path the script gains that the rewrite does not cover fails every case instead
# of reaching the host's real /data.
#
# Each case pins whether the boot restarts, what it exits with, and what proof it leaves.
#
# TO WATCH THIS FAIL -- before trusting a green run: point $shipped at a scratch copy of the
# script with one condition removed. Seeds, each run once:
#   * drop `! proven "$booted_name" "$booted_hash"` from the restart: "no-LAN, booted proven"
#   * replace `proven "$fallback" "$fallback_hash"` with `true`: "no-LAN, fallback unproven"
#     and "no-LAN, fallback proof stale"
#   * replace the /proc/mounts check with `true`: "LAN, /data not mounted"
#   * change the awk `$3` to `$2`: every "LAN" row, since the ping mock answers only the route's gateway
#   * add `[ -n "$gw" ] || exit 0` after the route read: "no-LAN, no default route"
#   * set `IFACE=eth0`: every "LAN" row, since the ip mock answers only for wlan0

setup() {
  local root
  root=$(cd "$BATS_TEST_DIRNAME/../../.." && pwd)
  shipped=${KIOSK_NETCHECK_UNDER_TEST:-$root/meta-wisekiosk/recipes-core/kiosk-netcheck/files/kiosk-netcheck}
  scratch=$BATS_TEST_TMPDIR
  script=$scratch/kiosk-netcheck
  sed -e "s|/data/|$scratch/data/|g" -e "s|/data |$scratch/data |g" \
    -e "s|/proc/uptime|$scratch/uptime|g" -e "s|/proc/mounts|$scratch/mounts|g" \
    "$shipped" >"$script"
  make_mocks
}

make_mocks() {
  mkdir -p "$scratch/bin"
  cat >"$scratch/bin/rauc" <<MOCK
#!/bin/sh
[ -e "$scratch/rauc.fails" ] && exit 1
cat "$scratch/rauc.out"
MOCK
  cat >"$scratch/bin/ip" <<MOCK
#!/bin/sh
[ "\$*" = "route show default dev wlan0" ] && [ -e "$scratch/route" ] && echo "default via 192.0.2.1 dev wlan0"
exit 0
MOCK
  cat >"$scratch/bin/ping" <<MOCK
#!/bin/sh
for last; do :; done
[ -e "$scratch/lan" ] && [ "\$last" = 192.0.2.1 ]
MOCK
  cat >"$scratch/bin/sleep" <<MOCK
#!/bin/sh
echo "\$(( \$(cut -d. -f1 "$scratch/uptime") + \$1 )).00 50.00" > "$scratch/uptime"
MOCK
  cat >"$scratch/bin/fw_printenv" <<'MOCK'
#!/bin/sh
echo "BOOT_ORDER=B A"
MOCK
  cat >"$scratch/bin/systemctl" <<MOCK
#!/bin/sh
echo "\$*" >> "$scratch/systemctl.log"
MOCK
  chmod +x "$scratch/bin/"*
}

# scenario NET MOUNTED A-HASH A-PROOF B-STATUS B-HASH B-PROOF RAUC
#   NET is up (default route, gateway answers), silent (default route, gateway silent) or none
#   (no default route); MOUNTED and RAUC are yes/no; a proof of "-" is no proof file. The booted slot is A.
scenario() {
  mkdir -p "$scratch/data/kiosk-netcheck"
  echo "100.00 50.00" >"$scratch/uptime"
  if [ "$1" != none ]; then touch "$scratch/route"; fi
  if [ "$1" = up ]; then touch "$scratch/lan"; fi
  if [ "$2" = yes ]; then
    echo "/dev/mmcblk0p4 $scratch/data ext4 rw 0 0" >"$scratch/mounts"
  else
    echo "/dev/root / ext4 rw 0 0" >"$scratch/mounts"
  fi
  if [ "$4" != - ]; then printf '%s\n' "$4" >"$scratch/data/kiosk-netcheck/reached.A"; fi
  if [ "$7" != - ]; then printf '%s\n' "$7" >"$scratch/data/kiosk-netcheck/reached.B"; fi
  if [ "$8" != yes ]; then touch "$scratch/rauc.fails"; fi
  cat >"$scratch/rauc.out" <<OUT
RAUC_SLOTS='1 2'
RAUC_SLOT_STATE_1='booted'
RAUC_SLOT_BOOT_STATUS_1='good'
RAUC_SLOT_BOOTNAME_1='A'
RAUC_SLOT_STATUS_BUNDLE_HASH_1='$3'
RAUC_SLOT_STATE_2='inactive'
RAUC_SLOT_BOOT_STATUS_2='$5'
RAUC_SLOT_BOOTNAME_2='B'
RAUC_SLOT_STATUS_BUNDLE_HASH_2='$6'
OUT
}

# expect_outcome EXIT RESTARTS PROOF_A -- runs the script and compares its exit code, whether it
#   asked systemctl to reboot (yes/no), and slot A's proof afterwards ("-" for none).
expect_outcome() {
  local want_rc=$1 want_restart=$2 want_proof=$3 restarted=no proof=-
  run env PATH="$scratch/bin:$PATH" sh "$script"
  if grep -q reboot "$scratch/systemctl.log" 2>/dev/null; then restarted=yes; fi
  if [ -e "$scratch/data/kiosk-netcheck/reached.A" ]; then proof=$(cat "$scratch/data/kiosk-netcheck/reached.A"); fi
  if [ "$status" != "$want_rc" ] || [ "$restarted" != "$want_restart" ] || [ "$proof" != "$want_proof" ]; then
    echo "exit $status restart $restarted proof $proof; want exit $want_rc restart $want_restart proof $want_proof"
    echo "$output"
    return 1
  fi
}

@test "the rewrite reaches every /data and /proc path the script names" {
  run grep -n -E '(^|[^a-z])/(data|proc)[/ ]' "$script"
  [ "$status" -le 1 ]
  local line unrewritten=
  while IFS= read -r line; do
    case $line in
      *"$scratch"*) ;;
      *) unrewritten+="$line"$'\n' ;;
    esac
  done <<<"$output"
  [ -z "$unrewritten" ] || {
    echo "the script names a /data or /proc path the rewrite does not cover:"
    echo "$unrewritten"
    return 1
  }
}

@test "LAN, booted unproven: proof written" {
  scenario up yes hA - good hB hB yes
  expect_outcome 0 no hA
}

@test "LAN, booted proven: proof kept" {
  scenario up yes hA hA good hB hB yes
  expect_outcome 0 no hA
}

@test "LAN, stale proof: proof replaced" {
  scenario up yes hA old good hB hB yes
  expect_outcome 0 no hA
}

@test "LAN, rauc unreadable: nothing recorded" {
  scenario up yes hA - good hB hB no
  expect_outcome 0 no -
}

@test "LAN, /data not mounted: nothing recorded" {
  scenario up no hA - good hB hB yes
  expect_outcome 0 no -
}

@test "LAN, booted hash empty: nothing recorded" {
  scenario up yes '' - good hB hB yes
  expect_outcome 0 no -
}

@test "no-LAN, booted unproven, fallback proven: restart" {
  scenario silent yes hA - good hB hB yes
  expect_outcome 1 yes -
}

@test "no-LAN, booted proven: withhold, no restart" {
  scenario silent yes hA hA good hB hB yes
  expect_outcome 1 no hA
}

@test "no-LAN, fallback unproven: withhold, no restart" {
  scenario silent yes hA - good hB - yes
  expect_outcome 1 no -
}

@test "no-LAN, fallback proof stale: withhold, no restart" {
  scenario silent yes hA - good hB old yes
  expect_outcome 1 no -
}

@test "no-LAN, rauc unreadable: mark good, no restart" {
  scenario silent yes hA - good hB hB no
  expect_outcome 0 no -
}

@test "no-LAN, no good fallback: mark good, no restart" {
  scenario silent yes hA - bad hB hB yes
  expect_outcome 0 no -
}

@test "no-LAN, booted hash empty (flashed slot): restart" {
  scenario silent yes '' - good hB hB yes
  expect_outcome 1 yes -
}

@test "no-LAN, no default route, booted unproven, fallback proven: restart" {
  scenario none yes hA - good hB hB yes
  expect_outcome 1 yes -
}
