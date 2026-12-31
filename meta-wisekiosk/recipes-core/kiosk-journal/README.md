# kiosk-journal

`kiosk-journal_1.0.bb` keeps the systemd journal on `/data`, so a failed A/B update leaves its logs
behind. It installs:

- `99-kiosk-journal.conf` (`tmpfiles.d`): creates `/data/log` and `/data/log/journal` (group
  `systemd-journal`) and links `/var/log/journal` to the latter.
- `persistent.conf` (`journald.conf.d`): `Storage=persistent`, `SystemMaxUse=64M`,
  `SystemMaxFileSize=8M`.
- `kiosk-journal-flush.service`: a oneshot that runs `journalctl --flush` after
  `systemd-tmpfiles-setup.service` and journald, with `/data` mounted, to move the volatile journal
  into the persistent one. It first runs `systemd-tmpfiles --create` on `99-kiosk-journal.conf`, so
  the log folder exists on the mounted `/data` whichever unit mounted it and however early the boot's
  tmpfiles run came.
- `kiosk-journal-rotate.path` and `kiosk-journal-rotate.service`: the path unit waits for timesyncd's
  `/run/systemd/timesync/synchronized`, then starts a oneshot that runs `journalctl --rotate` once,
  after the flush.

## How it fits

- `VOLATILE_LOG_DIR` stays unset: systemd's `do_install` reads it, so setting it rebuilds systemd
  and WebKit with it ([`docs/image.md`](../../../docs/image.md) §"What a rebuild costs").
- The flush is a unit of its own: an `After=systemd-tmpfiles-setup.service` drop-in on
  `systemd-journal-flush` forms an ordering cycle, which systemd breaks by deleting the tmpfiles job.
- The `L` line in the tmpfiles file takes four dashes before the target; a fifth is read as the Age
  field and breaks the link.
- The journal is rotated once the clock is synchronised. journald rotates on a backward clock step but
  not on a forward one, and the vacuum at `SystemMaxUse` deletes archived files oldest head first. A
  boot whose clock starts behind would otherwise keep writing into a file headed at the early time,
  and that file is deleted ahead of older logs.
- The trigger is a path unit, not `time-sync.target`: `systemd-time-wait-sync` is disabled, so
  `time-sync.target` is reached when the clock is restored from `/data`, not when it is synchronised.
  The path unit queues no job until the flag appears, so a board without network still reaches
  `boot-complete.target`.
- The rotate runs after the flush. A soft-reboot keeps `/run`, so the flag already exists when the new
  userspace starts and the path unit fires at once. A rotate that ran before the flush would end only
  the runtime journal, and the flush would then open a persistent live file headed at the early,
  flushed entries.
- Entries written before the sync keep their early time and are the first deleted at the cap. A file
  opened by a backward step in the middle of a boot is not ended by a later correction.

Part of [the device](../../../docs/device.md).

## Knobs

- `SystemMaxUse` and `SystemMaxFileSize` in `persistent.conf`: the cap must stay well above the
  working set, because journald drops early-boot entries when it runs out of free space, and the
  flush time scales with the journal's current size.
