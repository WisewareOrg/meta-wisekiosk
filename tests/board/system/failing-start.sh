#!/bin/sh
# Make a start fail: the WiFi chip fails early in it, as the driver leaves a chip that rejects its firmware, or
# the kernel crashes.
# Usage: failing-start.sh RECORD GIVE_UP_S GIVE_UP_UNIT FAULT STARTS
#   FAULT   chip        the chip fails once, and can be started again in the same start
#           wifi        the chip fails, and every later load of brcmfmac in the start fails too
#           crash       the kernel crashes
#   STARTS  how many starts to act in; from the next one on it does nothing
# Run at start by a unit that either removes itself before it runs this (Unit.removal), so it runs in one start,
# or stays, so it acts in STARTS starts. It arms GIVE_UP_UNIT to restart the start at GIVE_UP_S of uptime if wlan0
# has no IPv4 address. For chip and wifi it waits for wlan0, and, unless the appliance's recovery has already run,
# removes brcmfmac_wcc, which gives the chip back as a rejected firmware does. It judges nothing. Each start it
# acts in appends one block to RECORD, in order and each line only if reached:
#   boot=BOOT_ID
#   fault=FAULT
#   reset_cause=HEX                 the firmware's reset cause of this start; empty if it gave none
#   give_up=0|1                     GIVE_UP_UNIT is armed; with 0 it stops
#   survived=1                      with crash, the start outlived the crash command
#   wlan0=0|1                       wlan0 appeared within GIVE_UP_S; with 0 it stops
#   recovery=none|started|unknown   whether kiosk-wifi-reload.service had started; unless none it stops
#   rule=ok|failed                  with wifi, whether the every-load rule was written; with failed it stops
#   rc=N                            the exit status of removing brcmfmac_wcc
#   wlan0_after=0|1                 whether wlan0 was still there after it
#   gave_up=1                       GIVE_UP_UNIT restarted this start
set -u
record=$1
give_up_s=$2
give_up_unit=$3
fault=$4
starts=$5

log() {
    echo "$*" >> "$record"
}

touch "$record"
[ "$(grep -c '^boot=' "$record")" -lt "$starts" ] || exit 0
log "boot=$(cat /proc/sys/kernel/random/boot_id)"
log "fault=$fault"
log "reset_cause=$(hexdump -v -e '"0x" 4/1 "%02x"' /proc/device-tree/chosen/bootloader/rsts)"
if ! systemd-run --unit="$give_up_unit" --on-boot="$give_up_s" --timer-property=AccuracySec=1s /bin/sh -c \
    "ip -4 addr show dev wlan0 | grep -q inet || { echo gave_up=1 >> $record; sync; systemctl reboot; }"; then
    log give_up=0
    exit 0
fi
log give_up=1
if [ "$fault" = crash ]; then
    sync
    echo c > /proc/sysrq-trigger
    log survived=1
    sync
    exit 0
fi
if ! udevadm wait --timeout="$give_up_s" /sys/class/net/wlan0; then log wlan0=0; exit 0; fi
log wlan0=1
started=$(systemctl show -p InactiveExitTimestampMonotonic --value kiosk-wifi-reload.service)
case "$started" in
0) log recovery=none ;;
"" | *[!0-9]*) log recovery=unknown; exit 0 ;;
*) log recovery=started; exit 0 ;;
esac
if [ "$fault" = wifi ]; then
    if mkdir -p /run/modprobe.d && echo "install brcmfmac /bin/false" > /run/modprobe.d/test-failing-start.conf; then
        log rule=ok
    else
        log rule=failed
        exit 0
    fi
fi
modprobe -r brcmfmac_wcc
log "rc=$?"
if [ -e /sys/class/net/wlan0 ]; then log wlan0_after=1; else log wlan0_after=0; fi
