# rauc

`rauc-conf.bbappend` supplies every machine's RAUC configuration, `files/system.conf`:
bootloader `uboot`, the keyring at
`/etc/rauc/keyring.pem`, status and data under `/data/rauc`, and two ext4 rootfs slots, `A` on
`/dev/mmcblk0p2` and `B` on `/dev/mmcblk0p3`, each with `resize=true`. The bbappend also adds
`e2fsprogs-resize2fs` to `RDEPENDS`, which `resize=true` runs on the board.

## How it fits

- meta-autonomos-raspberrypi's own `rauc-conf.bbappend` prepends only its `files/${MACHINE}` directory;
  this one prepends the layer's `files/`, so `system.conf` resolves here for every machine.
- The `compatible=` line in `files/system.conf` is the placeholder `autonomos-set-at-build`; the build
  replaces it with `autonomos-${MACHINE}`, so a board never reads the value in the file
  ([`docs/updates.md`](../../../docs/updates.md) §"The one-way lock").
- `compatible` and the keyring decide which bundles the board accepts; see
  [`docs/updates.md`](../../../docs/updates.md) §"The one-way lock".
- `resize=true` is read from the running system's `system.conf`, so an install made from an image whose
  file lacks it leaves that slot's filesystem at its content size until the slot is next written.
- `boot-attempts-primary=3` and `boot-attempts=9` are the tries RAUC writes when it installs an image and when
  it marks one good. 3 is RAUC's default, written out because the U-Boot script depends on it
  ([`recipes-bsp/u-boot`](../../recipes-bsp/u-boot/README.md)); the two files must agree.
- `/data/rauc` holds the status file and each slot's adaptive-update index.

Part of [the updates path](../../../docs/updates.md).

## Knobs

- Slot devices and `bootname`: the `[slot.rootfs.N]` sections.
- `boot-attempts-primary`, `boot-attempts`: 3 and 9, as the boot script counts them.
- `compatible`, `[keyring] path`: the one-way lock of [`docs/updates.md`](../../../docs/updates.md) §"The one-way lock".
