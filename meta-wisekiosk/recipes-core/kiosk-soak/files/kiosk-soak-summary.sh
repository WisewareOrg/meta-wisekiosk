#!/bin/sh
# Kiosk soak summary: report over the samples kiosk-soak.sh took.
#
#   kiosk-soak-summary.sh [N]   report over the last N samples (default: all)
#
# Env: KIOSK_SOAK_LOG (default /data/kiosk-soak.log). `kiosk-soak.sh --summary [N]` runs this.
# The fields are those kiosk-soak.sh writes.
set -eu
LOG=${KIOSK_SOAK_LOG:-/data/kiosk-soak.log}
N=${1:-0}
case $N in
  '' | *[!0-9]* | 0) SRC=$(cat -- "$LOG") ;;
  *) SRC=$(tail -n "$N" <"$LOG") ;;
esac
printf '%s\n' "$SRC" | awk '
  { for (i = 1; i <= NF; i++) { split($i, kv, "="); v[kv[1]] = kv[2] }
    n++
    if (first == "") { first = v["ts"]; frss = v["rss_total"]; fboot = v["boot"] }
    last = v["ts"]; lrss = v["rss_total"]
    # A gap is a delta above 450 s, 1.5x the 300 s timer cadence.
    if (prevts != "" && prevts + 450 < v["ts"] + 0) { gaps++; if (v["ts"] - prevts > maxgap) maxgap = v["ts"] - prevts }
    prevts = v["ts"]
    if (v["boot"] != fboot && !(v["boot"] in seen)) { seen[v["boot"]] = 1; reboots++ }
    if (v["pid"] != "none") { if (prevpid != "" && v["pid"] != prevpid) restarts++; prevpid = v["pid"] }
    else down++
    if (v["rss_total"] + 0 > maxrss || maxrss == 0) maxrss = v["rss_total"] + 0
    if (minrss == 0 || v["rss_total"] + 0 < minrss) minrss = v["rss_total"] + 0
    if (v["load1"] + 0 > maxload) maxload = v["load1"] + 0
    if (v["temp"] + 0 > maxtemp) maxtemp = v["temp"] + 0
    if (v["thr"] !~ /^0x0$/) thr++
  }
  END {
    hours = (last - first) / 3600
    printf "  samples          %d over %.1f h\n", n, hours
    printf "  %-16s %d\n", "reboots", reboots + 0
    printf "  browser restarts %d\n", restarts + 0
    if (gaps > 0) printf "  ts gaps          %d (largest %ds) <-- series not contiguous\n", gaps + 0, maxgap + 0
    printf "  samples w/o browser  %d %s\n", down + 0, (down > 0 ? "<-- kiosk was down" : "")
    printf "  rss_total range  %d .. %d kB\n", minrss, maxrss
    printf "  rss_total ends   %d -> %d kB (endpoint delta %+d -- NOT a rate)\n", frss, lrss, lrss - frss
    if (reboots > 0 || gaps > 0) {
      if (reboots > 0 && gaps > 0) reason = "reboot + ts gap"
      else if (reboots > 0) reason = "reboot"
      else reason = "ts gap"
      printf "  slope            n/a  (%s -- memory series is not one contiguous run)\n", reason
    }
    else if (2 == n) printf "  slope            n/a  (two-point series -- endpoint delta above is the only estimate)\n"
    else if (last - first > 1800) printf "  slope            %+.1f kB/h  (n=%d)\n", (lrss - frss) / hours, n
    printf "  peak temp        %.1f C\n", maxtemp
    printf "  peak load1       %.2f  (includes the sampler wake-up itself)\n", maxload
    printf "  throttled        %d sample(s) with thr != 0x0\n", thr + 0
  }'
