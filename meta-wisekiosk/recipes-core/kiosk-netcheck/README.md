# kiosk-netcheck

`kiosk-netcheck_1.0.bb` does two jobs for a board that is reached only over WiFi: it withholds RAUC
good-marking when a boot has no usable LAN (`kiosk-netcheck`), and it brings back a WiFi chip that
failed to take its firmware at boot (`kiosk-wifi-reload`).

## kiosk-netcheck

The recipe installs `/usr/bin/kiosk-netcheck` and `kiosk-netcheck.service`. The service
is a oneshot ordered `Before=boot-complete.target` and `RequiredBy` it; `rauc-mark-good.service`
requires that target. The script waits up to `DEADLINE` seconds for the default gateway of `IFACE`
to answer a ping. If it does, it exits 0 and, when `/data` is mounted, records that the booted slot
reached the network. If it does not, a non-zero exit leaves the target unreached, so the slot is
not marked good, the U-Boot boot counter is not reset, and three such boots drop the slot from
`BOOT_ORDER`.

### How it fits

- The proof is `/data/kiosk-netcheck/reached.<bootname>`, holding the slot's RAUC bundle hash, so it
  lapses when the slot is rewritten. A slot written by the card flash has no bundle hash and is
  never proven.
- It never marks a slot bad. With no LAN it exits 1 (withholds) only when another slot is good. It
  also restarts the boot, once, when the booted slot has never reached the network and that good
  fallback has. It exits 0 and lets the slot be marked good when no good fallback is known or the
  RAUC status cannot be read.
- The deadline and interface are fixed in the script, with no override, and the gateway comes from the
  interface's default route.
- It depends on `rauc`, `libubootenv-bin` (`fw_printenv`) and busybox (`ip`, `ping`).

## kiosk-wifi-reload

`kiosk-wifi-reload.service` is a oneshot with `RemainAfterExit=yes` that runs `/usr/bin/kiosk-wifi-reload`
when `wlan0` is absent. Two triggers start it: a udev rule on the kernel's `unbind` of a Broadcom SDIO
function (`SDIO_ID` `02D0:*`), which brcmfmac sends when it gives the chip back after a failed
firmware download, and `kiosk-wifi-reload.timer` at a deadline after boot, for a failure that sends no such
event. While `wlan0` is absent, the script unloads and loads brcmfmac up to `ATTEMPTS` times, each
time waiting up to `WAIT` seconds for `wlan0`. If `wlan0` is still absent, it exits 1, and the unit's
`FailureAction=reboot` restarts the board.

### How it fits

- A recovered boot adds no restart. How U-Boot counts a restart is in
  [`updates.md`](../../../docs/updates.md) §"Falling back".
- `wpa_supplicant` waits on the `wlan0` device, so a recovered `wlan0` lets its pending start go ahead
  or its next restart succeed.
- It reads nothing of RAUC, `/data` or the U-Boot environment. Whether a slot is healthy is
  [`kiosk-netcheck`](#kiosk-netcheck)'s decision.
- It depends on `kmod` (`modprobe`), `udev` (`udevadm`) and `systemd` (the rule's `systemctl`).

### Conventions

- **The recovery reloads brcmfmac with its holders**, which re-probes the chip's SDIO functions in the
  kernel's order. Not a bind of the SDIO functions (it needs their names and the kernel's probe order),
  not a rebind of the SD host controller (its device name differs per SoC), not a brcmfmac patch that
  retries the download (the layer carries only upstream kernel commits), and not toggling the chip's
  `WL_ON` line (a board GPIO the GPU firmware owns). A fault a reload does not clear is left to the restart that follows.
- **Two triggers, the `unbind` event and a deadline.** Not the deadline alone, which starts later than
  the event and leaves the Zero W little margin under TST041<!-- WiFi chip fails at boot -->'s bound. Not a match on the kernel's failure message, whose text
  changes between kernel versions. Not a start from `kiosk-netcheck`'s poll, which owns the slot-health
  decision. Not `OnFailure=` on the `wlan0` device job, which never fires: a device job that times out
  does not fail the device unit.
- **A reload that fails or hangs fails the unit, and `FailureAction=reboot` restarts the board.** The
  script exits 1 when the reloads have not brought `wlan0` back, and `TimeoutStartSec=120` fails a
  reload that never returns. U-Boot counts the restart like any boot, so nothing here reads RAUC's slot
  status or keeps a count of its own. A oneshot stopped by `SIGTERM` has failed too, so stopping the
  unit by hand, or a shutdown during the reloads, also restarts the board. A reload that `SIGTERM`
  does not end is killed after the unit's `TimeoutStopSec`, and the restart waits for that. Not a
  `systemctl --no-block reboot` in the script: it restarts no hung reload, and would be a second path
  to the same restart.
- **The udev rule hands off to systemd** with `RUN+="systemctl --no-block start …"`. Not `modprobe` in
  the rule itself: `RUN` is for short tasks and its output is attributed to nothing. Not
  `ENV{SYSTEMD_WANTS}`: it applies when a device unit is activated, and an SDIO function is not one.
- **Once per boot** comes from `RemainAfterExit=yes` and exit 0 when `wlan0` comes back: a second
  trigger merges into a running job, and a later start is a no-op on the active unit. When the reloads
  fail, the restart is already under way. Not `StartLimitBurst=1`
  (a second mechanism for the same rule, which fails a later start where `RemainAfterExit=yes` skips it),
  not a marker in `/run`.
- **The unload runs only when `/sys/module/brcmfmac` exists**, and it is judged by
  `/sys/module/brcmfmac` afterwards, not by kmod's exit code: kmod 31 exits 1 from a
  `--remove-holders` unload that did remove the module. A module still there is logged as an unload
  failure, and the attempt goes on to its wait either way, so every attempt ends at the same point and
  the attempt count holds. Not reading kmod's output or exit code, not skipping the wait after a failed unload
  (a slow download would be lost), and not retrying the unload outside the attempt count.

### Knobs

- `ATTEMPTS` and `WAIT` in `files/kiosk-wifi-reload`.
- `OnBootSec` in `files/kiosk-wifi-reload.timer`: the deadline trigger.
- `TimeoutStartSec` in `files/kiosk-wifi-reload.service`: how long the reloads may run before the
  unit fails.

To keep WiFi down on purpose, mask the unit: `systemctl mask kiosk-wifi-reload.service`. A plain
`modprobe -r brcmfmac` already fails on a healthy board because the vendor module holds it, and a
removal that succeeds is undone by this recovery unless the unit is masked.

Part of [the device](../../../docs/device.md).
