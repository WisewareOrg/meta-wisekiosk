#!/bin/sh
# Cut the board off the network, restore it, and keep a record. Usage: outage.sh OUTAGE_S GIVE_UP_S
# Pins the network to a BSSID no access point carries (memory only), un-pins after OUTAGE_S, and
# reboots at GIVE_UP_S after the un-pin if wlan0 still has no IPv4 address.
record=/tmp/test-outage.record
outage_s=$1
give_up_s=$2

uptime_s() {
  cut -d' ' -f1 /proc/uptime
}

wpa_field() {
  wpa_status=$(wpa_cli -i wlan0 status)
  sed -n "s/^$1=//p" <<EOF
$wpa_status
EOF
}

wpa_state() {
  state=$(wpa_field wpa_state)
  echo "${state:-UNKNOWN}"
}

has_ipv4() {
  addrs=$(ip -4 -o addr show dev wlan0)
  case $addrs in
    *inet*) echo 1 ;;
    *) echo 0 ;;
  esac
}

log() {
  echo "$*" | tee -a "$record"
}

trace() {
  trace_uptime=$(uptime_s)
  trace_state=$(wpa_state)
  trace_ipv4=$(has_ipv4)
  log "trace $trace_uptime $trace_state has_ipv4=$trace_ipv4"
}

reached() {
  now_s=$(uptime_s)
  awk -v now="$now_s" -v target="$1" 'BEGIN { exit !(now >= target) }'
}

id=$(wpa_field id)
rm -f "$record"
log "id $id"

wpa_cli -i wlan0 set_network "$id" bssid ff:ff:ff:ff:ff:ff >/dev/null
wpa_cli -i wlan0 disconnect >/dev/null
wpa_cli -i wlan0 reconnect >/dev/null
cut_at=$(uptime_s)
log "cut $cut_at"

restore_at=$(awk -v t="$cut_at" -v s="$outage_s" 'BEGIN { print t + s }')
until reached "$restore_at"; do
  trace
  sleep 1
done

t0=$(uptime_s)
log "t0 $t0"
wpa_cli -i wlan0 set_network "$id" bssid any >/dev/null

give_up_at=$(awk -v t="$t0" -v s="$give_up_s" 'BEGIN { print t + s }')
ipv4=$(has_ipv4)
while [ "$ipv4" = 0 ]; do
  if reached "$give_up_at"; then
    systemctl reboot
    exit 0
  fi
  trace
  sleep 1
  ipv4=$(has_ipv4)
done
trace
