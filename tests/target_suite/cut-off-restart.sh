#!/bin/sh
# Cut the board off the network now, then take it down. Usage: cut-off-restart.sh DELAY_S ACTION
# Pins the network to a BSSID no access point carries (memory only). ACTION `reboot` restarts the
# board DELAY_S later. ACTION `hold` leaves the cut for the host to cut the power, and un-pins after
# 120 s if the board is still up, so a host that never cuts it does not strand the board.
delay_s=$1
action=$2
hold_limit_s=120

id=$(wpa_cli -i wlan0 status | sed -n 's/^id=//p')
if [ -n "$id" ]; then
    wpa_cli -i wlan0 set_network "$id" bssid ff:ff:ff:ff:ff:ff > /dev/null
    wpa_cli -i wlan0 disconnect > /dev/null
    wpa_cli -i wlan0 reconnect > /dev/null
fi
sleep "$delay_s"
if [ "$action" = reboot ]; then
    systemctl reboot
    exit 0
fi
sleep "$hold_limit_s"
if [ -n "$id" ]; then
    wpa_cli -i wlan0 set_network "$id" bssid any > /dev/null
fi
