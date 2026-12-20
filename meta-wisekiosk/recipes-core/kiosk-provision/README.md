# kiosk-provision

`kiosk-provision_1.0.bb` installs `kiosk-provision`, `kiosk-seed-config` and
`kiosk-provision.service`. The image carries no site configuration; the service runs once at boot
(`WantedBy=sysinit.target`, after `/boot` is mounted and `data.mount`, before `wpa_supplicant`, `systemd-timesyncd`,
`kiosk.service` and `network-pre.target`) and:

- logs `ok` or `MISSING` for `wpa_supplicant.conf`, `kiosk.conf` and `resolv.conf` under
  `/boot/config`, and `UNPROVISIONED` when any is missing;
- copies `wpa_supplicant.conf`, `hostname`, `resolv.conf` and `kiosk.conf` from `/boot/config` into
  `/run/kiosk`, stripping a leading UTF-8 BOM and the CR of each CRLF, and never writes `/boot`; a file
  `sed` cannot read gets no copy and a `could not clean` journal line;
- sets the hostname from the copy, kernel and `/etc/hostname`;
- when `/data` is mounted, copies the rootfs's `/etc/machine-id` to `/data/etc/machine-id` when `/data` has none;
- when `/data` is mounted, runs `kiosk-seed-config`, which copies `/usr/share/wisekiosk/config.example.json` to
  `/data/config/config.json` only when no `config.json` exists.

The two `/data` steps are skipped, with a journal line, when `/data` is not mounted; the rest
still runs. It always exits 0.

## How it fits

- `wpa_supplicant`, `kiosk.service` and the resolver (`/etc/resolv.conf` links to
  `/run/kiosk/resolv.conf`) read the copies in `/run/kiosk`. This unit's `Before=` list orders it ahead of
  each reader, and `Wants=network-pre.target` makes the target part of the boot so that ordering holds.
- A change to `/boot/config` over ssh applies at the next boot, or after `systemctl restart
  kiosk-provision` and then a restart of the reader.
- The machine-id cannot be applied here: journald reads it before `/data` is mounted. A RAUC
  slot-post-install hook writes it into the new slot from `/data/etc/machine-id`.
- An unprovisioned board has no network; recovery is a USB keyboard on tty2.

Part of [the device](../../../docs/device.md).

## Knobs

- `/boot/config/{wpa_supplicant.conf,kiosk.conf,resolv.conf,hostname}`: the site files, templates
  from [`recipes-bsp/bootfiles`](../../recipes-bsp/bootfiles/README.md); `/data/config/config.json`: the app's.
- `ROOT` in `kiosk-seed-config` relocates every path it touches, for tests; a real boot leaves it
  empty.
