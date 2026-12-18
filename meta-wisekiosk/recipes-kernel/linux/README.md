# linux

`linux-raspberrypi_6.12.bbappend` pins the Raspberry Pi kernel and adds a patch set, kernel config fragments and an assembler path map to it.
`FILESEXTRAPATHS:prepend` points at `files/`, and each item is a `SRC_URI` entry.

Patches (upstream format, not edited here):
- `brcmfmac-52e8726d6782.patch`: mainline commit 52e8726d6782 (v6.14), which makes the brcmfmac SDIO
  scatter-gather code fail the transfer on running out of list entries instead of dereferencing NULL.
- `0001-wifi-brcmfmac-report-requested-bssid-on-connect-failure.patch`: `brcmf_cfg80211_connect`
  records the BSSID it joins in the interface's profile, so a station connect that fails names that
  BSS.
- `0001-pstore-ram-default-ftrace-zone.patch`: `ramoops_parse_dt` defaults the pstore ftrace zone to
  64 KiB when `CONFIG_PSTORE_FTRACE` is enabled and the device tree gives no `ftrace-size`.

Config fragments:
- `lockup-detect.cfg`: soft-lockup detector, panicking on a lockup.
- `pstore-ftrace.cfg`: `CONFIG_PSTORE_FTRACE=y`.
- `panel-mode.cfg`: embeds `panel-mode.bconf` in the kernel as its bootconfig (`CONFIG_BOOT_CONFIG_EMBED`, which
  forces it on every boot). The file holds `kernel.video = "HDMI-A-1:1280x720@60"`, the kernel's `video=`
  parameter, and the bbappend installs it into the kernel source tree, where the fragment names it by a relative path.
- `debug-info.cfg`: turns on DWARF debug information at the toolchain default and turns module
  compression off, so the modules ship uncompressed. `do_package` strips them, so no debug information
  reaches the image or the bundle: it stays in `kernel-dbg`, which no image installs, in deploy's
  `modules-<m>.tgz`, which holds the modules as installed and before stripping, and in sstate. The purpose
  is the compiled-sources list ([`docs/security.md`](../../../docs/security.md) §"What is scanned and where").
- `board.cfg`: switches off subsystems this board has no device or user for (media, Bluetooth, CAN,
  MTD, USB serial and storage, most filesystems, NFS and CIFS, mac80211 and non-Broadcom WLAN vendors,
  most traffic-control schedulers and classifiers, ram disks) and presets no loop devices.

## How it fits

- The recorders in `lockup-detect.cfg` and `pstore-ftrace.cfg` write to pstore, which survives a reset.
  The soft-lockup detector runs at the kernel's default threshold. The ftrace zone is recorded only when `/sys/kernel/debug/pstore/record_ftrace` is 1.
  `tools/kiosk-install.sh` clears pstore before an install, so a read-back after a reset
  holds only that install's records.
- The kernel series is held by `PREFERRED_VERSION_linux-raspberrypi` in `includes/kiosk.yaml`. This layer pins
  the commit itself (`SRCREV_machine`) and the version that commit's `Makefile` states (`LINUX_VERSION`).
  Renovate moves both to the head of `rpi-6.12.y` in one pull request, reading the version from that branch's
  `Makefile`; poky's `do_kernel_version_sanity_check` fails any build whose two disagree. The file is named for
  the 6.12 recipe so the pin reaches no other version's recipe. A move to another series edits
  `PREFERRED_VERSION_linux-raspberrypi`, the bbappend's filename and, in `renovate.json`, the
  `rpi-kernel-makefile` datasource URL and the commit manager's `currentValueTemplate`.
- `panel-mode.cfg`: embeds `panel-mode.bconf` in the kernel as its bootconfig (`CONFIG_BOOT_CONFIG_EMBED`, which
  forces it on every boot). The file holds `kernel.video = "HDMI-A-1:1280x720@60"`, the kernel's `video=`
  parameter, and the bbappend installs it into the kernel source tree, where the fragment names it by a relative path.
- `debug-info.cfg`: turns on DWARF debug information at the toolchain default and turns module
  compression off, so the modules ship uncompressed. `do_package` strips them, so no debug information
  reaches the image or the bundle: it stays in `kernel-dbg`, which no image installs, in deploy's
  `modules-<m>.tgz`, which holds the modules as installed and before stripping, and in sstate. The purpose
  is the compiled-sources list ([`docs/security.md`](../../../docs/security.md) §"What is scanned and where").
- `board.cfg`: switches off subsystems this board has no device or user for (media, Bluetooth, CAN,
  MTD, USB serial and storage, most filesystems, NFS and CIFS, mac80211 and non-Broadcom WLAN vendors,
  most traffic-control schedulers and classifiers, ram disks) and presets no loop devices.

## How it fits

- The recorders in `lockup-detect.cfg` and `pstore-ftrace.cfg` write to pstore, which survives a reset.
  The soft-lockup detector runs at the kernel's default threshold. The ftrace zone is recorded only when `/sys/kernel/debug/pstore/record_ftrace` is 1.
  `tools/kiosk-install.sh` clears pstore before an install, so a read-back after a reset
  holds only that install's records.
- The kernel series is held by `PREFERRED_VERSION_linux-raspberrypi` in `includes/kiosk.yaml`. This layer pins
  the commit itself (`SRCREV_machine`) and the version that commit's `Makefile` states (`LINUX_VERSION`).
  Renovate moves both to
  the head of `rpi-6.12.y` in one pull request, reading the version from that branch's `Makefile`; poky's
  `do_kernel_version_sanity_check` fails any build whose two disagree. The file is named for the 6.12 recipe
  so the pin reaches no other version's recipe. A move to another series edits the bbappend's filename and, in
  `renovate.json`, the `rpi-kernel-makefile` datasource URL and the commit manager's `currentValueTemplate`.
- `panel-mode.cfg` pairs with the firmware settings in [`recipes-bsp/bootfiles`](../../recipes-bsp/bootfiles/README.md).
- `board.cfg` leaves NETFILTER to meta-autonomos's `k3s-netfilter.cfg`, keeps SND and SND_SOC (DRM_VC4
  depends on them), and sets no symbol that something else selects, since such a line has no effect.
- `KAFLAGS` in the bbappend maps the assembler (`.S`) source path that ccache relativises, so poky's
  kernel SPDX names it; the bbappend's comment gives the mechanism.
- Changing a fragment rebuilds the kernel and its modules.

Part of [the device](../../../docs/device.md).

## Knobs

- The panel mode: `kernel.video` in `files/panel-mode.bconf`.
- Which subsystems are present: the `# CONFIG_X is not set` lines in `files/board.cfg`.
- Soft-lockup panic and pstore ftrace: the two small fragments.
