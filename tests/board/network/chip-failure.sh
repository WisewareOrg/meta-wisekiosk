#!/bin/sh
# Fail the WiFi chip once, early in the boot, as the driver leaves a chip that rejects its firmware.
# Usage: chip-failure.sh RECORD GIVE_UP_S GIVE_UP_UNIT WHOLE_BOOT
# Run at boot by a unit that removes itself before it runs this (Unit.removal), so it runs in one boot. It arms
# GIVE_UP_UNIT to restart the boot at GIVE_UP_S of uptime if wlan0 has no IPv4 address, waits for wlan0, and,
# unless the appliance's recovery has already run, removes brcmfmac_wcc, which gives the chip back as a rejected
# firmware does. With WHOLE_BOOT 1, every later load of brcmfmac in the boot fails. It judges nothing; RECORD
# gets, in order and each only if reached:
#   boot=BOOT_ID
#   give_up=0|1                     GIVE_UP_UNIT is armed; with 0 it stops
#   wlan0=0|1                       wlan0 appeared within GIVE_UP_S; with 0 it stops
#   recovery=none|started|unknown   whether kiosk-wifi-reload.service had started; unless none it stops
#   rule=ok|failed                  with WHOLE_BOOT 1, whether the every-load rule was written; with failed it stops
#   rc=N                            the exit status of removing brcmfmac_wcc
#   wlan0_after=0|1                 whether wlan0 was still there after it
set -u
record=$1
give_up_s=$2
give_up_unit=$3
whole_boot=$4

log() {
  echo "$*" >>"$record"
}

boot_id=$(cat /proc/sys/kernel/random/boot_id)
log "boot=$boot_id"
if ! systemd-run --unit="$give_up_unit" --on-boot="$give_up_s" --timer-property=AccuracySec=1s \
  /bin/sh -c 'ip -4 addr show dev wlan0 | grep -q inet || systemctl reboot'; then
  log give_up=0
  exit 0
fi
log give_up=1
if ! udevadm wait --timeout="$give_up_s" /sys/class/net/wlan0; then
  log wlan0=0; exit 0
fi
log wlan0=1
started=$(systemctl show -p InactiveExitTimestampMonotonic --value kiosk-wifi-reload.service)
case "$started" in
  0) log recovery=none ;;
  "" | *[!0-9]*)
    log recovery=unknown; exit 0
    ;;
  *)
    log recovery=started; exit 0
    ;;
esac
if [ "$whole_boot" = 1 ]; then
  if mkdir -p /run/modprobe.d && echo "install brcmfmac /bin/false" >/run/modprobe.d/test-chip-failure.conf; then
    log rule=ok
  else
    log rule=failed
    exit 0
  fi
fi
modprobe -r brcmfmac_wcc
log "rc=$?"
if [ -e /sys/class/net/wlan0 ]; then log wlan0_after=1; else log wlan0_after=0; fi
