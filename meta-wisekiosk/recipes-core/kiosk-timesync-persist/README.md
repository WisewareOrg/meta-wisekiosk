# kiosk-timesync-persist

`kiosk-timesync-persist_1.0.bb` installs `kiosk-timesync-dir.service` and a drop-in,
`10-persist-clock.conf`, for `systemd-timesyncd.service`. The oneshot creates
`/data/systemd-timesync` owned by `systemd-timesync` before timesyncd starts; the drop-in
`BindPaths=` that directory onto `/var/lib/systemd/timesync`, so timesyncd's saved clock lives on
`/data`.

It also installs `kiosk-clock-epoch-save.service`, run by `kiosk-clock-epoch-save.timer` a minute after
boot and every 15 minutes and by `kiosk-clock-epoch-save.path` whenever the journal starts a new file,
and `kiosk-clock-epoch-shutdown.service`, which runs at shutdown. Each dates `/usr/lib/clock-epoch` with
the clock.

## How it fits

- PID 1 sets the clock at its start, before journald writes anything, to `/usr/lib/clock-epoch`'s
  modification time when the file exists and to its built-in epoch, systemd's reproducible source
  date many months behind, when it does not; it does not read timesyncd's saved clock. A boot's
  journal is headed with that start time, and cap cleanup deletes files by it
  ([`recipes-core/kiosk-journal`](../kiosk-journal/README.md)), so a start at the built-in epoch puts
  a boot's logs first in line. Dated `clock-epoch` keeps what a boot logs before reaching a time
  server, as an outage leaves it, readable in turn (SRS020<!-- Logs survive a time cut off from the network -->).
- The saves date the file with the clock whether or not timesyncd has synchronised it, so a board
  that never reaches a time server still starts each boot where the last one left off. A power cut
  skips the shutdown save, so the next boot starts at the last save: up to 15 minutes back, but never
  before the newest journal file, whose start the path unit saves.
- `/usr/lib/clock-epoch` is on the slot; the bundle's post-install hook dates the slot it has just
  written ([`recipes-core/bundles`](../bundles/README.md)).
- A board powered off for days starts that far behind, until timesyncd reaches a time server
  (SRS007<!-- Corrects a wrong clock -->).
- timesyncd restores its own saved clock from `/data` seconds after it starts, and moves the clock
  forward when that is later; why the clock a new slot boots with matters is
  [`docs/updates.md`](../../../docs/updates.md) §"What a new slot carries".
- timesyncd runs under `ProtectSystem=strict`, so the directory is bound with `BindPaths=`; a write
  through a symlink to `/data` fails read-only. The leading `-` skips the bind when the source is
  missing, so a `/data` failure degrades to a non-persistent boot.
- timesyncd pulls the stager in with `Wants=`, so a failed stage leaves NTP running. The stager has
  no `RemainAfterExit=`, so it runs again at every timesyncd start.

Part of [the device](../../../docs/device.md).
