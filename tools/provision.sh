#!/usr/bin/env bash
# Write per-site configuration to a fresh card's /data, the card's fourth partition. The image carries
# none of it.
#
#   tools/provision.sh <device>      -- e.g. /dev/sdX or /dev/mmcblkN
#
# Refuses a device whose sysfs `removable` is not 1. Mounts partition 4 (a bare 4 for /dev/sdX; mmcblk
# and nvme interpose a `p`) on a temporary directory, writes the configuration, checks the modes and
# owners, and unmounts on every exit path. mount, umount and the writes run under sudo, or `sudo -A`
# when SUDO_ASKPASS is set; secrets.yaml is read as the invoking user. Values come from secrets.yaml
# and are never echoed.
#
# Exit: 0 provisioned and unmounted; 2 no device given; 1 any refusal or failure.
set -euo pipefail

usage() {
    echo "usage: provision.sh <device>" >&2
    exit 2
}

[ "$#" -eq 1 ] || usage
DEVICE=$1
SEC=${KIOSK_SECRETS:-$HOME/.config/wisekiosk/secrets.yaml}

if [ -n "${SUDO_ASKPASS:-}" ]; then SUDO=(sudo -A); else SUDO=(sudo); fi

if [ ! -b "$DEVICE" ]; then
    echo "Error: Device not found or not a block device: $DEVICE"
    exit 1
fi
if [ "$(cat "/sys/block/$(basename "$(readlink -f "$DEVICE")")/removable" 2>/dev/null)" != 1 ]; then
    echo "Error: $DEVICE is not a removable device (sysfs removable is not 1) -- refusing to write to it." >&2
    echo "Use a USB card reader; a built-in slot that reports removable=0 cannot be provisioned." >&2
    exit 1
fi
case "$DEVICE" in
    *mmcblk*|*nvme*) PART="${DEVICE}p4" ;;
    *)               PART="${DEVICE}4"  ;;
esac
if [ ! -b "$PART" ]; then
    echo "Error: $PART is not a block device -- flash the card first, and check the device name"
    exit 1
fi

# The kiosk-recover recipe's files/ copy is installed as /data/RECOVER.sh.
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
RECOVER_SRC="$REPO/meta-wisekiosk/recipes-core/kiosk-recover/files/kiosk-recover"
[ -r "$RECOVER_SRC" ] || { echo "recovery script missing at $RECOVER_SRC"; exit 1; }

[ -r "$SEC" ] || {
    echo "no secrets at $SEC"
    echo "copy secrets.yaml.tmpl there and fill it in, or set KIOSK_SECRETS"
    exit 1
}

val() { sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*\"\(.*\)\"[[:space:]]*$/\1/p" "$SEC" | head -n1; }
SSID=$(val WIFI_SSID);      PSK=$(val WIFI_PSK_HASH)
URL=$(val KIOSK_URL);       HOST=$(val KIOSK_HOSTNAME)
NS=$(val KIOSK_NAMESERVER); MID=$(val KIOSK_MACHINE_ID)

for pair in SSID:WIFI_SSID PSK:WIFI_PSK_HASH HOST:KIOSK_HOSTNAME NS:KIOSK_NAMESERVER; do
    n=${pair%%:*}; real=${pair#*:}
    [ -n "${!n}" ] || { echo "secrets.yaml is missing $real"; exit 1; }
done

# machine-id: 32 lowercase hex, generated per device when secrets.yaml has none.
if [ -z "$MID" ]; then
    MID=$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')
    echo "generated a machine-id (not stored in secrets.yaml -- add it to keep it stable)"
fi
if [ "${#MID}" -ne 32 ] || [ -n "$(printf '%s' "$MID" | tr -d '0-9a-f')" ]; then
    echo "KIOSK_MACHINE_ID must be 32 lowercase hex characters"; exit 1
fi

STAGE=$(mktemp -d)
MNT=$(mktemp -d)
mounted=0
cleanup() {
    if [ "$mounted" -eq 1 ]; then
        if "${SUDO[@]}" umount "$MNT"; then
            mounted=0
        else
            echo "WARNING: $MNT is still mounted"
        fi
    fi
    [ "$mounted" -eq 1 ] || rmdir "$MNT"
    rm -rf "$STAGE"
}
trap cleanup EXIT

mkdir -p "$STAGE/config" "$STAGE/etc"
chmod 0755 "$STAGE/config" "$STAGE/etc"
umask 077
cat > "$STAGE/config/wpa_supplicant.conf" <<EOF
ctrl_interface=/var/run/wpa_supplicant
ctrl_interface_group=0
update_config=1

network={
    key_mgmt=WPA-PSK
    ssid="$SSID"
    psk=$PSK
}
EOF
umask 022
# Unset KIOSK_URL writes a comment-only kiosk.conf, so kiosk.service uses its own default.
if [ -n "$URL" ]; then
    printf 'KIOSK_URL=%s\n' "$URL" > "$STAGE/config/kiosk.conf"
else
    # a comment, not an empty file: kiosk-provision logs UNPROVISIONED for an empty one
    printf '# no KIOSK_URL: kiosk.service uses its own default\n' > "$STAGE/config/kiosk.conf"
fi
printf '%s\n' "$HOST" > "$STAGE/config/hostname"
: > "$STAGE/config/resolv.conf"
for ns in $NS; do printf 'nameserver %s\n' "$ns" >> "$STAGE/config/resolv.conf"; done
printf '%s\n' "$MID" > "$STAGE/etc/machine-id"

"${SUDO[@]}" mount "$PART" "$MNT" || { echo "could not mount $PART"; exit 1; }
mounted=1

"${SUDO[@]}" install -d -o 0 -g 0 -m 0755 "$MNT/config" "$MNT/etc"
for f in "$STAGE/config/"*; do
    mode=0644
    [ "$(basename "$f")" = wpa_supplicant.conf ] && mode=0600
    "${SUDO[@]}" install -o 0 -g 0 -m "$mode" "$f" "$MNT/config/"
done
"${SUDO[@]}" install -o 0 -g 0 -m 0644 "$STAGE/etc/machine-id" "$MNT/etc/machine-id"
"${SUDO[@]}" install -o 0 -g 0 -m 0755 "$RECOVER_SRC" "$MNT/RECOVER.sh"

#   mode        wpa_supplicant.conf must be 0600; fires when the partition is the vfat boot
#               partition, which accepts a chmod and ignores it
#   ownership   files must be owned 0:0
bad=0
say() { printf 'VERIFY FAIL  %s\n' "$*" >&2; bad=1; }

mode=$(stat -c %a "$MNT/config/wpa_supplicant.conf")
[ "$mode" = "600" ] || say "wpa_supplicant.conf is mode $mode, must be 600"

for f in "$MNT/config/"* "$MNT/etc/machine-id"; do
    own=$(stat -c %u:%g "$f")
    [ "$own" = "0:0" ] || say "$f is owned by $own, must be 0:0"
done

# Checked apart from the loop above so a missing RECOVER.sh reports VERIFY FAIL instead of a stat error.
if [ -f "$MNT/RECOVER.sh" ]; then
    own=$(stat -c %u:%g "$MNT/RECOVER.sh")
    [ "$own" = "0:0" ] || say "$MNT/RECOVER.sh is owned by $own, must be 0:0"
else
    say "RECOVER.sh not delivered to $PART -- recovery script missing"
fi

if [ "$bad" -ne 0 ]; then
    echo "NOT provisioned -- do not boot this card" >&2
    exit 1
fi

sync
echo "provisioned $PART"
