# kiosk-timesync-persist

`kiosk-timesync-persist_1.0.bb` installs `kiosk-timesync-dir.service` and a drop-in,
`10-persist-clock.conf`, for `systemd-timesyncd.service`. The oneshot creates
`/data/systemd-timesync` owned by `systemd-timesync` before timesyncd starts; the drop-in
`BindPaths=` that directory onto `/var/lib/systemd/timesync`, so timesyncd's saved clock lives on
`/data`.

It also installs `kiosk-clock-epoch-save.service`, run by `kiosk-clock-epoch-save.timer` a minute after
boot and every 15 minutes, and `kiosk-clock-epoch-shutdown.service`, which runs at shutdown. Each dates
`/usr/lib/clock-epoch` with the clock, once timesyncd has synchronised it
(`/run/systemd/timesync/synchronized`).

## How it fits

- PID 1 starts the clock at the newer of its built-in epoch and `/usr/lib/clock-epoch`'s modification
  time, before journald writes anything; it does not read timesyncd's saved clock. The built-in epoch is
  systemd's reproducible source date, many months behind, and a boot's first journal file is headed
  with it: cap cleanup orders files across boots by head time and deletes that file first. Dated
  `clock-epoch`, a boot starts at the last synchronised time instead.
- `/usr/lib/clock-epoch` is on the slot; the bundle's post-install hook dates the slot it has just
  written ([`recipes-core/bundles`](../bundles/README.md)), so that slot's first boot starts at the
  install's time too.
- The shutdown save dates the file with the clock as it then stands, so a clock set wrong while the
  appliance was synchronised is what the next boot starts at: the recorded clock is what a restart
  trusts (TST015).

- timesyncd restores the saved clock within seconds of starting, long before NTP sync, so a slot an
  update has just written boots with a real clock; why that matters is
  [`docs/updates.md`](../../../docs/updates.md) §"What a new slot carries".
- timesyncd runs under `ProtectSystem=strict`, so the directory is bound with `BindPaths=`; a write
  through a symlink to `/data` fails read-only. The leading `-` skips the bind when the source is
  missing, so a `/data` failure degrades to a non-persistent boot.
- timesyncd pulls the stager in with `Wants=`, so a failed stage leaves NTP running. The stager has
  no `RemainAfterExit=`, so it runs again at every timesyncd start.

Part of [the device](../../../docs/device.md).
