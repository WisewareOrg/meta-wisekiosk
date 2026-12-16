#!/bin/sh
# Order the board's archived journal files by journald's own cleanup, and print each step. It judges nothing.
# Usage: cleanup-order.sh SNAPSHOT_DIR MARKER BOOT_ID
# Hard-links the archived files into SNAPSHOT_DIR, which must be on the journal's filesystem, then
# deletes them from the snapshot one at a time with `journalctl --vacuum-files`, which runs the same
# cleanup as the cap's. BOOT_ID is the cut-off boot's, as journald writes it: 32 hex digits.
# One line a step: `step DELETED files=N marker=0|1 older=N`, `older` counting the boots in the
# snapshot other than BOOT_ID. It stops once neither the marker nor an older boot is left, or one
# file is left: --vacuum-files=0 deletes nothing.
snapshot=$1
marker=$2
boot=$3

rm -rf "$snapshot"
mkdir -p "$snapshot"
for file in /data/log/journal/*/*@*.journal /data/log/journal/*/*@*.journal~; do
    [ -e "$file" ] && ln "$file" "$snapshot/"
done

report() {
    files=$(find "$snapshot" -type f | wc -l)
    marker_lines=$(journalctl -D "$snapshot" -t kiosk-log-marker -o cat --no-pager 2> /dev/null | grep -cx "$marker")
    older=$(journalctl -D "$snapshot" --list-boots --no-pager 2> /dev/null | grep -E '[0-9a-f]{32}' | grep -vc "$boot")
    marker_present=0
    [ "$marker_lines" -gt 0 ] && marker_present=1
    echo "step $deleted files=$files marker=$marker_present older=$older"
}

total=$(find "$snapshot" -type f | wc -l)
deleted=0
report
while [ "$deleted" -lt $((total - 1)) ] && { [ "$marker_present" = 1 ] || [ "$older" -gt 0 ]; }; do
    deleted=$((deleted + 1))
    journalctl -D "$snapshot" --vacuum-files=$((total - deleted)) > /dev/null 2>&1
    report
done
