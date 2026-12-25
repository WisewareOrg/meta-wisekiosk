# u-boot

`u-boot_%.bbappend` adds `files/kiosk.cfg` to the U-Boot build of every machine as a configuration fragment:
`CONFIG_BOOTDELAY=0` removes U-Boot's pause before it boots the kernel, and `CONFIG_WDT=y` with
`CONFIG_WATCHDOG=y` start the Raspberry Pi's hardware watchdog.

## How it fits

- The defconfig does not set `CONFIG_BOOTDELAY`, so U-Boot's Kconfig default of 2 seconds applies otherwise.
- U-Boot's own defaults for this chip pick the Pi's watchdog driver and start it at 15 s. `CONFIG_WATCHDOG`
  keeps it fed while U-Boot runs, so the 15 s cover only the kernel's start. A kernel that dies before it can
  restart the board is restarted by the watchdog, and U-Boot counts that start as a failed try
  ([`docs/updates.md`](../../../docs/updates.md) §"Falling back").
- No `uboot.env` is built or deployed. `boot.cmd.in` runs `saveenv` at first boot when `uboot.env` is
  absent from the FAT partition, which saves the compiled-in default. A card that already holds a saved
  env keeps its saved `bootdelay`; the change reaches a board only by reflash.
- The env block is shared with `BOOT_ORDER` and the RAUC slot counters, so it is baked into the build,
  not edited on a running board with `fw_setenv`.

Part of [the device](../../../docs/device.md).

## Knobs

- `files/kiosk.cfg`: `CONFIG_BOOTDELAY` is the pause (seconds) on freshly flashed cards. Removing the
  watchdog lines leaves a kernel that dies very early halted until the plug is pulled.
