#!/bin/sh
# Kiosk soak sampler.
#
#   kiosk-soak.sh              take one sample
#   kiosk-soak.sh --summary [N]   report over the last N samples (default: all), by kiosk-soak-summary.sh
#
# Env: KIOSK_SOAK_LOG (default /data/kiosk-soak.log), KIOSK_SOAK_MAXLINES (default 20000).
# busybox has no `ps -eo` or `df --output`, and its `free -m` reports KB, so memory is divided to
# MB here.
#
# The fields that are not self-evident from the printf below:
#   boot       first 8 of boot_id. A change means the device rebooted, and the
#              samples either side are not one series
#   pid        main browser pid. A change means the browser restarted; `none`
#              means it was not running at that sample
#   nproc      processes in the browser family (kiosk-browser plus its WPE children)
#   rss_total  RSS across that whole family, and the memory number that matters
#              -- the renderer is a separate process and holds most of it
#   thr        vcgencmd get_throttled. Anything but 0x0 means it throttled at
#              some point SINCE BOOT, not that it is throttling now
#   ent        entropy pool. Low is expected; the image has no rngd
set -eu
LOG=${KIOSK_SOAK_LOG:-/data/kiosk-soak.log}
MAXLINES=${KIOSK_SOAK_MAXLINES:-20000}

if [ "${1:-}" = "--summary" ]; then
  shift
  exec /usr/bin/kiosk-soak-summary.sh "$@"
fi

# ----------------------------------------------------------------- sample mode
COMM=kiosk-browser

# pidof, not pgrep -x: busybox's pgrep -x matches the full path the launcher runs as.
PID=$(pidof "$COMM") || PID=

# The browser family is kiosk-browser plus its WPE* children, found by walking /proc.
NPROC=0
RSS_TOTAL=0
for d in /proc/[0-9]*; do
  c=$(cat "$d/comm" 2>/dev/null) || continue
  case "$c" in
    WPE* | "$COMM")
      r=$(awk '/^VmRSS/{print $2}' "$d/status" 2>/dev/null) || r=
      [ -n "$r" ] && {
        NPROC=$((NPROC + 1))
        RSS_TOTAL=$((RSS_TOTAL + r))
      }
      ;;
  esac
done

RSS_MAIN=0
[ -n "$PID" ] && { RSS_MAIN=$(awk '/^VmRSS/{print $2}' "/proc/$PID/status" 2>/dev/null) || RSS_MAIN=; }

read -r L1 L5 L15 _ </proc/loadavg
UP=$(cut -d. -f1 /proc/uptime)
BOOT=$(cut -c1-8 /proc/sys/kernel/random/boot_id)
TEMP=$(awk '{printf "%.1f", $1 / 1000}' /sys/class/thermal/thermal_zone0/temp)
THR=$(vcgencmd get_throttled 2>/dev/null) || THR=
THR=${THR#*=}
ENT=$(cat /proc/sys/kernel/random/entropy_avail)
df_out=$(df /) || {
  echo "kiosk-soak: df / failed" >&2
  df_out=
}
DISK=$(printf '%s\n' "$df_out" | awk 'NR==2{gsub(/[ %]/, "", $5); print $5}')
free_out=$(free) || {
  echo "kiosk-soak: free failed" >&2
  free_out=
}
MU=$(printf '%s\n' "$free_out" | awk '/^Mem/{printf "%d", $3 / 1024}')
MA=$(printf '%s\n' "$free_out" | awk '/^Mem/{printf "%d", $7 / 1024}')

TS=$(date +%s)
ISO=$(date +%Y-%m-%dT%H:%M:%S%z)
FIRST=$(printf 'ts=%s iso=%s boot=%s up=%s load1=%s load5=%s load15=%s temp=%s thr=%s memused=%s memavail=%s' \
  "$TS" "$ISO" "$BOOT" "$UP" "$L1" "$L5" "$L15" "$TEMP" "${THR:-unknown}" "$MU" "$MA")
printf '%s ent=%s disk=%s browser=%s pid=%s nproc=%s rss_main=%s rss_total=%s\n' \
  "$FIRST" "$ENT" "$DISK" "$COMM" "${PID:-none}" "$NPROC" "$RSS_MAIN" "$RSS_TOTAL" \
  >>"$LOG"

# Trim the log to MAXLINES through a temp file and mv, so a reader never sees a truncated file.
lines=$(wc -l <"$LOG")
if [ "$lines" -gt "$MAXLINES" ]; then
  tail -n "$MAXLINES" "$LOG" >"$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi
