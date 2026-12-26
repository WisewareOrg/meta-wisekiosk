#!/bin/sh
# Order the board's archived journal files by journald's own cleanup, and print each step. It judges nothing.
# Usage: cleanup-order.sh SNAPSHOT_DIR MARKER BOOT_ID
# Hard-links the archived files into SNAPSHOT_DIR, which must be on the journal's filesystem, then
# deletes them from the snapshot one at a time with `journalctl --vacuum-files`, which runs the same
# cleanup as the cap's. BOOT_ID is the marker's boot, as journald writes it: 32 hex digits.
# One line a step: `step DELETED files=N marker=0|1 older=N`, `older` counting the boots in the
# snapshot other than BOOT_ID. It stops once neither the marker nor an older boot is left, or one
# file is left: --vacuum-files=0 deletes nothing.
set -eu
snapshot=$1
marker=$2
boot=$3

rm -rf "$snapshot"
mkdir -p "$snapshot"
for file in /data/log/journal/*/*@*.journal /data/log/journal/*/*@*.journal~; do
  [ -e "$file" ] && ln "$file" "$snapshot/"
done

count_files() {
  files=0
  for entry in "$snapshot"/*; do
    if [ -f "$entry" ]; then files=$((files + 1)); fi
  done
}

report() {
  count_files
  marker_log=$(journalctl -D "$snapshot" -t kiosk-log-marker -o cat --no-pager 2>/dev/null) || true
  marker_lines=$(printf '%s\n' "$marker_log" | grep -cx "$marker") || true
  boot_list=$(journalctl -D "$snapshot" --list-boots --no-pager 2>/dev/null) || true
  boots=$(printf '%s\n' "$boot_list" | grep -E '[0-9a-f]{32}') || true
  older=0
  [ -z "$boots" ] || older=$(printf '%s\n' "$boots" | grep -vc "$boot") || true
  marker_present=0
  [ "$marker_lines" -gt 0 ] && marker_present=1
  echo "step $deleted files=$files marker=$marker_present older=$older"
}

count_files
total=$files
deleted=0
report
while [ "$deleted" -lt $((total - 1)) ] && { [ "$marker_present" = 1 ] || [ "$older" -gt 0 ]; }; do
  deleted=$((deleted + 1))
  journalctl -D "$snapshot" --vacuum-files=$((total - deleted)) >/dev/null 2>&1 || true
  report
done
