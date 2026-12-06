# 0002 — Build the Raspberry Pi 3A+ as the 64-bit machine `raspberrypi3-64`

**Status:** accepted
**Decided:** 2026-12-06 (the design approved on #448 Pi 3A+ second board)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-06 — first written (#448 Pi 3A+ second board).

## Context

The image builds for one board, the Zero W, as the Yocto machine `raspberrypi0-wifi`. A Raspberry Pi
3A+ joins it as a second board, and a board's machine decides its kernel, device-tree list, U-Boot
configuration and kernel image format, so the machine is chosen before anything else about the second
board. The pinned `meta-raspberrypi` offers several machines that a 3A+ can run:

- the layer's update path is U-Boot with RAUC A/B slots, so the machine must support U-Boot;
- the `compatible` string is `autonomos-<machine>` ([`../updates.md`](../updates.md) §"The one-way lock"),
  so the choice is fixed for every board in the field once flashed;
- the owner's ruling is the least code, and no special case without something forcing it.

## Decision

**The 3A+ builds as `raspberrypi3-64`: aarch64, `rpi_arm64_config` for U-Boot, `Image` loaded with
`booti`, compatible `autonomos-raspberrypi3-64`.** Its kas entry point is `kiosk-raspberrypi3-64.yaml`,
beside the Zero W's, and both include the shared image `includes/kiosk.yaml`.

- Upstream already builds a board on this machine under the same U-Boot and RAUC A/B scheme:
  `raspberrypi0-2w-64.conf` includes `raspberrypi3-64.conf`, and meta-autonomos supports that board.
  The boot script template of `meta-rauc-raspberrypi` takes the kernel image type and boot command from
  the machine, so a 64-bit machine gets `Image` and `booti` with no change of ours.
- The machine's kernel defconfig is `bcm2711_defconfig`, the one the Raspberry Pi documentation names
  for 64-bit Pi 3, 3+ and Zero 2 W kernels.
- The machine's device-tree list carries `bcm2710-rpi-3-b-plus.dtb`; that a 3A+ loads it is inferred
  from the firmware file set, and bring-up checks it first.

## Alternatives considered

**`raspberrypi3`, the 32-bit Pi 3 machine.** It keeps the 32-bit boot scheme (`bootm`, `uImage`) the
Zero W already uses. Rejected: its defconfig is `bcm2709_defconfig`, a 32-bit ARMv7 build, and WPE
WebKit's JIT on ARMv7 is supported only with Thumb2 (`ARM_INSTRUCTION_SET = "thumb"` in `meta-webkit`),
where on aarch64 it is on by default. Neither machine lists a 3A+ device tree of its own, so 32-bit
gains nothing there. No tree figure measures the memory of either on a 3A+; memory on 512 MB under
64-bit is the cost this decision takes, unmeasured until bring-up.

**`raspberrypi-armv7`.** Its machine conf says "FIXME: This machine doesn't support u-boot (yet)",
which conflicts with the U-Boot and RAUC A/B scheme the layer's update path is built on. Rejected.

**`raspberrypi-armv8`.** A generic 64-bit machine whose device-tree list names every Pi it supports
(3B, 3B+, CM3, Zero 2, 4, 400, CM4, 5 and the CM5 variants), where `raspberrypi3-64` is the Pi 3 machine
and the one upstream's Zero 2 W already builds on. Rejected: a longer list builds device trees the
board never loads, and it is not the machine another board is already proven on.

## Consequences

- Every board type has its own `kiosk-<machine>.yaml`, and RAUC's one `system.conf` takes its
  `compatible` from the machine, so each board type refuses the other's bundles.
- The 3A+'s memory use, its boot time and the TST bounds are unmeasured until bring-up; the bounds stay
  the Zero W's until a measurement forces another.
- A change of machine for the 3A+ after boards are flashed would change the compatible and strand them.
