# kiosk-provision

`kiosk-provision_1.0.bb` installs `kiosk-provision`, `kiosk-seed-config` and
`kiosk-provision.service`. The image carries no site configuration; the service runs once at boot
(`WantedBy=sysinit.target`, after `/boot` is mounted, before `wpa_supplicant`, `systemd-timesyncd`,
`kiosk.service` and `network-pre.target`) and:

- refuses, exiting 1, when any of `wpa_supplicant.conf`, `hostname`, `resolv.conf` and `kiosk.conf`
  under `/boot/config` is missing or empty, or still holds `CHANGE_ME` on a line that is not a
  comment, and logs which file;
- sets the hostname from `/boot/config/hostname`, kernel and `/etc/hostname`;
- copies the rootfs's `/etc/machine-id` to `/data/etc/machine-id` when `/data` is mounted and has
  none.

`kiosk-seed-config` is installed here but run by the backend's unit (`ExecStartPre`), which seeds
`/data/config/config.json` from `/usr/share/wisekiosk/config.example.json` only when no `config.json`
exists.

## How it fits

- `wpa_supplicant.service` and `kiosk.service` both `Require` this unit, so a card whose files were
  never edited starts neither: no network and no browser, with the reason in the journal. The
  resolver link and `kiosk.conf` are read in place.
- The machine-id cannot be applied here: journald reads it before `/data` is mounted. A RAUC
  slot-post-install hook writes it into the new slot from `/data/etc/machine-id`.
- The card's owner fixes a refused card by editing the files in `/boot/config` on any machine; a USB
  keyboard on tty2 is the way in when the network is gone.

Part of [the device](../../../docs/device.md).

## Knobs

- `KIOSK_CONFIG_DIR` (default `/boot/config`): the directory checked; set, the script runs the check only.
- `/boot/config/{wpa_supplicant.conf,kiosk.conf,resolv.conf,hostname}`: the site files, templates
  from [`recipes-bsp/bootfiles`](../../recipes-bsp/bootfiles/README.md).
- `ROOT` in `kiosk-seed-config` relocates every path it touches, for tests; a real boot leaves it
  empty.
