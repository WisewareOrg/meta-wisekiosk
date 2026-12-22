# kiosk-netcheck

`kiosk-netcheck_1.0.bb` does two jobs for a board that is reached only over WiFi: it withholds RAUC
good-marking when a boot has no usable LAN (`kiosk-netcheck`), and it brings back a WiFi chip that
failed to take its firmware at boot (`kiosk-wifi-reload`). Both source one slot library,
`kiosk-slots.sh`, installed to `/usr/lib/kiosk-netcheck/`.

## kiosk-netcheck

The recipe installs `/usr/bin/kiosk-netcheck` and `kiosk-netcheck.service`. The service
is a oneshot ordered `Before=boot-complete.target` and `RequiredBy` it; `rauc-mark-good.service`
requires that target. The script waits up to `DEADLINE` seconds for the default gateway of `IFACE`
to answer a ping. If it does, it exits 0 and, when `/data` is mounted, records that the booted slot
reached the network. If it does not, a non-zero exit leaves the target unreached, so the slot is
not marked good, the U-Boot boot counter is not reset, and three such boots drop the slot from
`BOOT_ORDER`.

## How it fits

- The proof is `/data/kiosk-netcheck/reached.<bootname>`, holding the slot's RAUC bundle hash, so it
  lapses when the slot is rewritten. A slot written by the card flash has no bundle hash and is
  never proven.
- It never marks a slot bad. With no LAN it exits 1 (withholds) only when another slot is good. It
  also restarts the boot, once, when the booted slot has never reached the network and that good
  fallback has. It exits 0 and lets the slot be marked good when no good fallback is known or the
  RAUC status cannot be read.
- The deadline and interface are fixed in the script, with no override, and the gateway comes from the
  interface's default route.
- When it reaches the LAN with `/data` mounted, it also clears the recovery-restart count
  (`/data/kiosk-netcheck/wifi-restarts`) that `kiosk-wifi-reload` keeps.
- It depends on `rauc`, `libubootenv-bin` (`fw_printenv`) and busybox (`ip`, `ping`).

## kiosk-wifi-reload

`kiosk-wifi-reload.service` is a oneshot with `RemainAfterExit=yes` that runs `/usr/bin/kiosk-wifi-reload`
when `wlan0` is absent. Two triggers start it: a udev rule on the kernel's `unbind` of a Broadcom SDIO
function (`SDIO_ID` `02D0:*`), which brcmfmac sends when it gives the chip back after a failed
firmware download, and `kiosk-wifi-reload.timer` 30 s after boot, for a failure that sends no such
event. The script, while `wlan0` is absent, unloads and loads brcmfmac up to `ATTEMPTS` times, each
time waiting up to `WAIT` seconds for `wlan0`. If `wlan0` still does not appear it restarts the board
once, and only then:

- RAUC's slot status is readable and `/data` is mounted;
- the restart count on `/data` is below `MAX_RESTARTS`;
- the booted slot is good, so U-Boot boots it again; or the booted slot is bad and the other slot is
  good and its image has reached the network, so U-Boot falls back to it; or RAUC names no booted slot
  or no status for it and every listed slot has reached the network and one is good.

Anything else logs `GIVING UP:` with the reason. Every decided outcome exits 0.

### How it fits

- A recovered boot adds no restart and leaves A/B counting untouched. A restart spends one boot
  attempt, which the next good-marked boot gives back.
- The count of restarts is added to before each restart and cleared by `kiosk-netcheck` when the board
  reaches its LAN, so at most `MAX_RESTARTS` recovery restarts happen in a row, whatever RAUC or U-Boot
  report. Not cleared when `wlan0` returns, which never happens on a healthy boot where the recovery does
  not run, and not on a give-up, which would let a dead chip restart the board at every power-on. The slot rule reads RAUC's "good" as "in `BOOT_ORDER` with an attempt left", which is the
  test `boot.cmd.in` applies; see [`rauc`](../rauc/README.md).
- `wpa_supplicant` waits on the `wlan0` device, so a recovered `wlan0` lets its pending start go ahead
  or its next restart succeed.

### Conventions

- **The recovery reloads brcmfmac with its holders**, which re-probes the chip's SDIO functions in the
  kernel's order. Not a bind of the SDIO functions (it needs their names and the kernel's probe order),
  not a rebind of the SD host controller (its device name differs per SoC), not a brcmfmac patch that
  retries the download (the layer carries only upstream kernel commits), and not toggling the chip's
  `WL_ON` line (a board GPIO the GPU firmware owns). A fault a reload cannot clear is not recovered.
- **Two triggers, the `unbind` event and a 30 s deadline.** Not the deadline alone, which starts later than
  the event and leaves the Zero W little margin under TST041's bound. Not a match on the kernel's failure message, whose text
  changes between kernel versions. Not a start from `kiosk-netcheck`'s poll, which owns the slot-health
  decision. Not `OnFailure=` on the `wlan0` device job, which never fires: a device job that times out
  does not fail the device unit.
- **The restart is bounded by the slot rule and the count together.** Not systemd's `FailureAction=` or
  the hardware watchdog, which cannot read the slot state. Not a restart on every failed boot: with a dead
  chip both slots' counters run out, `boot.cmd.in` resets them, and the board loops between slots. Not
  the slot rule alone, which ends a chain only while its reading of RAUC's "good" (How it fits) holds. Not
  a restart toward a fallback from `kiosk-netcheck`, which would roll the board back after an access
  point is down for three boots.
- **The udev rule hands off to systemd** with `RUN+="systemctl --no-block start …"`. Not `modprobe` in
  the rule itself: `RUN` is for short tasks and its output is attributed to nothing. Not
  `ENV{SYSTEMD_WANTS}`: it applies when a device unit is activated, and an SDIO function is not one.
- **Once per boot** comes from `RemainAfterExit=yes` and exit 0 on every decided outcome: a second
  trigger merges into a running job, and a later start is a no-op on the active unit. Not exit 1 on
  giving up (a later trigger could run the reloads again), not `StartLimitBurst=1` (unclear whether a
  start skipped by the condition counts), not a marker in `/run`.
- **Ordered `Before=boot-complete.target`**, so good-marking waits for the decision and the slot rule
  never reads a counter that `kiosk-netcheck`'s "mark good anyway" has raised in the same boot. The
  unit is not required by the target, so a failed recovery cannot hold good-marking back. Not timing
  alone: that needs two numbers in two scripts to agree.
- **One slot library** (`kiosk-slots.sh`) holds "good and proven", the proof's path and format and the
  restart count, so the two scripts cannot disagree. Not a copy in each script, and not a command-line
  mode on `kiosk-netcheck` for the recovery to parse.
- **The unload runs only when `/sys/module/brcmfmac` exists**, and it is judged by
  `/sys/module/brcmfmac` afterwards, not by kmod's exit code: kmod 31 exits 1 from a
  `--remove-holders` unload that did remove the module. A module still there is logged as an unload
  failure, and the attempt goes on to its wait either way, so every attempt ends at the same point and
  the cap holds. Not reading kmod's output or exit code, not skipping the wait after a failed unload
  (a slow download would be lost), and not retrying the unload outside the attempt count.
- **`TimeoutStartSec=120`** is longer than `ATTEMPTS` times `WAIT` plus the unload waits, and still bounds a
  `modprobe` that hangs. Not a figure close to that sum, and not no timeout.

### Dependencies

It depends on `kmod` (`modprobe`), `udev` (`udevadm`) and `systemd` (`systemctl`).

### Knobs

- `ATTEMPTS`, `WAIT` and `MAX_RESTARTS` in `files/kiosk-wifi-reload`.
- `OnBootSec` in `files/kiosk-wifi-reload.timer`: the deadline trigger.

To keep WiFi down on purpose, mask the unit: `systemctl mask kiosk-wifi-reload.service`. A plain
`modprobe -r brcmfmac` already fails on a healthy board because the vendor module holds it, and a
removal that succeeds is undone by this recovery unless the unit is masked.

Part of [the device](../../../docs/device.md).
