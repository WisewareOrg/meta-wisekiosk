# u-boot

`u-boot_%.bbappend` adds `files/kiosk.cfg` to the U-Boot build of every machine as a configuration fragment:
`CONFIG_BOOTDELAY=0` removes U-Boot's pause before it boots the kernel, and `CONFIG_WDT=y` with
`CONFIG_WATCHDOG=y` turn on U-Boot's watchdog support (see "How it fits"). `rpi-u-boot-scr.bbappend` replaces
meta-rauc-community's `boot.cmd.in` with `files/boot.cmd.in`, which counts the starts and keeps the backup
of the slot settings.

## Counting

| Tries left | Means | Counted down by |
|---|---|---|
| 3 to 1 | installed, not yet started successfully | every start |
| 9 to 4 | good | restarts only; at 4, the next restart sets 0 and starts the other slot |
| 0 | given up, or empty | |

- **A restart is told from a power-on by the reset cause the Raspberry Pi firmware leaves in the device tree.**
  `0x1000` is a power-on. Anything else counts as a restart, a missing value included, so an unknown cause can never
  keep a broken image in place.
- **The rule needs every failed start to end in a restart**, because one that just stops is never counted. The script's
  `reset`, the hardware watchdog and the two systemd limits in `kiosk-hardware` see to that. Removing one of them can
  lock the board onto a broken image.
- **When neither slot has tries left, both get 9.** With 3, power cuts would count against an image that had been good.
- **A slot restored from the backup sector gets 9**, because it may have been marked good after the backup was written.
  An image still on trial gets the longer count once. What that leaves unreached is in
  [`docs/updates.md`](../../../docs/updates.md) §"Falling back".
- The 3 and the 9 are also in RAUC's `system.conf`.

## The backup sector

A power cut while `/boot/uboot.env` is being written can break its checksum. U-Boot then falls back to its defaults,
which start slot A whichever image was in use. So the boot script keeps a backup of the slot settings, with the slot it
last started, in one checksummed sector at 1 MiB on the card. That is in the empty space before partition 1;
`tests/host_suite/test_card_image.py` fails if partition 1 starts at or before that sector. When `uboot.env` is lost, the script takes the settings from there.

Two rules keep one copy whole through any number of cuts:

- The backup is written only on a start that found `uboot.env` whole, and before `uboot.env` is changed.
- A start that recovers from the backup does not write it, because it is then the only whole copy.

A new card has no backup until its second start. If the settings are lost before then, the defaults start slot A, the
only image a new card has started.

U-Boot can keep two copies of its settings itself, which is the more usual design. It was passed over on one judgement:
it changes the format of the settings, so an image from a branch without the change could not read or update them, and
the bench boards run images from many branches. The backup leaves `uboot.env` as every image expects it. It is a sector
and not a file, so that it adds no write to partition 1, which both images need to start.

The costs:

- The recovery code is this layer's own, where the two copies would have been U-Boot's.
- `uboot.env` is still written on partition 1.
- The backup does not show on a mounted card, and copying only the partitions leaves it behind.

## How it fits

- The defconfig does not set `CONFIG_BOOTDELAY`, so U-Boot's Kconfig default of 2 seconds applies otherwise.
- With the watchdog support on, U-Boot 2025.04's Kconfig defaults for this chip select the `bcm2835` driver and
  start it at 15 s (read from its sources; not measured on a board). `CONFIG_WATCHDOG` keeps it fed while U-Boot
  runs, so the 15 s cover only the kernel's start. A kernel that dies before it can restart the board is restarted
  by the watchdog, and U-Boot counts that start as a failed try
  ([`docs/updates.md`](../../../docs/updates.md) §"Falling back").
- No `uboot.env` is built or deployed. A card with no tries in `uboot.env` gets slot A with 9 on its first start
  (or the backup's values, see "The backup sector"), and the script saves them. A card that already holds a
  saved env keeps its saved `bootdelay`; the change reaches a board only by reflash.
- The env block is shared with `BOOT_ORDER` and the RAUC slot counters, so it is baked into the build,
  not edited on a running board with `fw_setenv`.

Part of [the device](../../../docs/device.md).

## Knobs

- `files/kiosk.cfg`: `CONFIG_BOOTDELAY` is the pause (seconds) on freshly flashed cards. Removing the
  watchdog lines leaves a kernel that dies very early halted until the plug is pulled.
