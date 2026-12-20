# kiosk-provision

`kiosk-provision_1.0.bb` installs `kiosk-provision`, `kiosk-seed-config` and
`kiosk-provision.service`. The image carries no site configuration; the service runs once at boot
(`WantedBy=sysinit.target`, after `/boot` is mounted and `data.mount`, before `wpa_supplicant`, `systemd-timesyncd`,
`kiosk.service` and `network-pre.target`) and:

- logs `ok` or `MISSING` for `wpa_supplicant.conf`, `kiosk.conf` and `resolv.conf` under
  `/boot/config`, and `UNPROVISIONED` when any is missing;
- sets the hostname from `/boot/config/hostname`, kernel and `/etc/hostname`;
- when `/data` is mounted, copies the rootfs's `/etc/machine-id` to `/data/etc/machine-id` when `/data` has none;
- when `/data` is mounted, runs `kiosk-seed-config`, which copies `/usr/share/wisekiosk/config.example.json` to
  `/data/config/config.json` only when no `config.json` exists.

The two `/data` steps are skipped, with a journal line, when `/data` is not mounted; the rest
still runs. It always exits 0.

## How it fits

- `wpa_supplicant` and `kiosk.service` read `/boot/config` directly and `/etc/resolv.conf` is a boot-time copy of `/boot/config/resolv.conf`; they need
  nothing from this script.
- The machine-id cannot be applied here: journald reads it before `/data` is mounted. A RAUC
  slot-post-install hook writes it into the new slot from `/data/etc/machine-id`.
- An unprovisioned board has no network; recovery is a USB keyboard on tty2.

Part of [the device](../../../docs/device.md).

## Knobs

- `/boot/config/{wpa_supplicant.conf,kiosk.conf,resolv.conf,hostname}`: the site files, templates
  from [`recipes-bsp/bootfiles`](../../recipes-bsp/bootfiles/README.md); `/data/config/config.json`: the app's.
- `ROOT` in `kiosk-seed-config` relocates every path it touches, for tests; a real boot leaves it
  empty.
