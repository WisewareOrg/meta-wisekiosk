#!/bin/sh
# Fail the WiFi chip once, as the driver leaves one that rejects its firmware, and print what it did.
# Usage: kiosk-test-wifi-fault.sh NONCE EVERY_LOAD GIVE_UP_TIMER RECOVERY_UNIT RULE_FILE
# EVERY_LOAD is 0 or 1: with 1, RULE_FILE is written so that every later load of brcmfmac fails in this boot.
# It judges nothing; chip_failure.py reads the lines, which are, in order and each only if reached:
#   start nonce=NONCE boot=BOOT_ID uptime=SECONDS
#   skipped: no give-up                the give-up timer is not enabled; the script stops
#   cannot tell                        the recovery unit's start time is unreadable; it stops
#   real-fault                         the recovery had already run; it stops
#   rule=1 | rule=0                    the every-load rule was written, or not (then it stops)
#   wlan0_before=0|1 wcc_before=0|1    whether wlan0 and brcmfmac_wcc were present
#   not ready                          one of them was absent; it stops
#   injected SECONDS rc=N wlan0_after=0|1   brcmfmac_wcc was removed, with its exit status
nonce=$1
every_load=$2
give_up_timer=$3
recovery_unit=$4
rule_file=$5

read -r up _ < /proc/uptime
echo "start nonce=$nonce boot=$(cat /proc/sys/kernel/random/boot_id) uptime=$up"
[ "$(systemctl is-enabled "$give_up_timer")" = enabled ] || { echo "skipped: no give-up"; exit 0; }
left=$(systemctl show -p InactiveExitTimestampMonotonic --value "$recovery_unit")
case "$left" in
"" | *[!0-9]*) echo "cannot tell"; exit 0 ;;
0) ;;
*) echo real-fault; exit 0 ;;
esac
if [ "$every_load" = 1 ]; then
    if mkdir -p "$(dirname "$rule_file")" && echo "install brcmfmac /bin/false" > "$rule_file"; then
        echo rule=1
    else
        echo rule=0
        exit 0
    fi
fi
if [ -e /sys/class/net/wlan0 ]; then wlan0=1; else wlan0=0; fi
if [ -e /sys/module/brcmfmac_wcc ]; then wcc=1; else wcc=0; fi
echo "wlan0_before=$wlan0 wcc_before=$wcc"
[ "$wlan0$wcc" = 11 ] || { echo "not ready"; exit 0; }
modprobe -r brcmfmac_wcc
rc=$?
read -r up _ < /proc/uptime
if [ -e /sys/class/net/wlan0 ]; then wlan0=1; else wlan0=0; fi
echo "injected $up rc=$rc wlan0_after=$wlan0"
