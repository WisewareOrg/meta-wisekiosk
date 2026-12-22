# 0007 — Recover a WiFi chip that fails at boot by reloading its driver, with a bounded restart as the last resort

**Status:** accepted
**Decided:** 2026-12-22 (#568 WiFi chip firmware recovery)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-22 — first written (#568 WiFi chip firmware recovery).

## Context

On a Pi 3A+ (and by the same rule a Zero W) the WiFi chip sometimes fails to take its firmware at
boot: brcmfmac logs `dongle image file download failed`, gives the chip back, and `wlan0` never
appears. Nothing in the driver retries. The board stays off the network, `kiosk-netcheck` withholds
good-marking, and only a power cut brings it back; one such boot on the bench ran 6401 s with
`wpa_supplicant` failing every 95 s. A board reached only over WiFi that nobody can power-cycle is
stranded.

The recovery needs a trigger, an action, an owner for the policy, a last resort that cannot loop, and
a place to live. Each was weighed against three criteria: a boot with the fault recovers inside that
boot within the 60 s of TST011<!-- Restart to the panel -->; a healthy boot is unchanged; no sequence of failures can loop the
board or leave it needing hands.

## Decision

- **Triggers.** A udev rule on the `unbind` of a Broadcom SDIO function (`SDIO_ID` `02D0:*`), which
  brcmfmac sends on its own failure path, and a timer 30 s after boot for a failure that sends no
  such event. Both start one oneshot service that runs at most once per boot.
- **Action.** Unload brcmfmac with its holders and load it again, up to 3 times, each waiting up to
  10 s for `wlan0`.
- **Owner.** One script, `kiosk-wifi-reload`, owns the attempt count, the wait and the restart decision.
- **Last resort.** If the reloads fail, restart the board once, only toward a slot U-Boot will boot
  with an attempt left: the booted slot while RAUC calls it good, otherwise the other slot when RAUC
  calls it good and its image has reached the network. A count of recovery restarts on `/data`,
  cleared when the board reaches its LAN, stops them at 5 in a row.
- **Home.** The `kiosk-netcheck` recipe, which owns slot health and the proof an image reached the
  network.

## Alternatives considered

**Trigger.**
- Matching the kernel message text in the journal: it parses log text that changes between kernel
  versions.
- Extending `kiosk-netcheck`'s poll: that loop owns the slot-health decision, and a driver retry in
  it would change its timeline.
- `OnFailure=` on the `wlan0` device job: a device job that times out does not fail the device unit,
  so it never fires, and it adds the 90 s device timeout.
- The deadline alone: it adds 25 to 30 s to the observed fault, against 9 s of margin on the Zero W.
  A per-machine deadline adds an override for failure modes nobody has seen.
- A boot-started unit that waits for `wlan0` then recovers: the `unbind` start merges into the wait.

**Action.**
- Binding the functions through `/sys/bus/sdio/drivers/brcmfmac/bind`: it needs the function names
  and order; the reload re-probes both in the kernel's order.
- Rebinding the `mmcnr` host controller: the platform-device name differs per SoC and nothing shows
  it is needed. It is the next step if a reload fails on a real fault.
- A downstream brcmfmac patch: the repo carries only upstream commits, and it rebuilds the kernel.
- Toggling `WL_ON` from userspace: a board-specific GPIO owned by the GPU firmware.
- `modprobe -r` without `--remove-holders`: it fails "in use" whenever the vendor module is loaded.

**Owner.**
- systemd `Restart=on-failure` with `StartLimitBurst=` and `StartLimitAction=` plus a guard unit:
  one policy split over four directives and two units.
- Retrying only on new `unbind` events: a probe that fails silently emits none.

**Last resort.**
- No restart: it strands the board.
- `StartLimitAction=reboot`, `FailureAction=reboot` or the hardware watchdog: unconditional, so none
  can read the slot state.
- Restarting on every failed boot and leaving the bound to U-Boot: with a dead chip the counters run
  out, `boot.cmd.in` resets both to 3 and the board loops between slots.
- Restarting at counter 0 without checking the other slot: it could land on an image that never
  reached the network, or hit that reset loop.
- Stopping at counter 0 for `kiosk-netcheck` to handle: with a proven booted image it withholds and
  the board strands.
- Extending `kiosk-netcheck` to restart toward a proven fallback: it would change its policy for every
  boot without a LAN, so an access point down for three boots would roll the board back.
- Relying on the slot rule alone to end a chain: it holds only while RAUC's "good" matches
  `boot.cmd.in`'s slot pick, a third-party equivalence a bump would not prompt anyone to re-read.
  A persistent "restarted last boot" marker strands the board after two faults in a row.
  Clearing the count when `wlan0` returns clears nothing on a healthy boot, where the recovery never
  runs; clearing it on a give-up lets a dead chip restart up to 5 times on every power-on.

**Home.**
- A new recipe in `recipes-connectivity` or beside `kiosk-netcheck`: it couples to `kiosk-netcheck`
  through a file path and an `RDEPENDS`.
- `kiosk-hardware`: its README scopes it to drop-in configuration with no binaries and no services.
- The `wpa-supplicant` bbappend: that recipe owns the supplicant, not the driver.

## Consequences

- A healthy boot is unchanged: a healthy boot has no `unbind`, and the timer's start at 30 s is
  skipped by the `wlan0` condition.
- A fault boot recovers in about 2 to 4 s with no restart and no A/B effect.
- A boot where the reloads fail costs one restart and one boot attempt, which the next good boot
  returns.
- A third failed boot in a row rolls the board back to the other slot, when that slot's image has
  reached the network.
- No more than 5 recovery restarts happen in a row, whatever RAUC or U-Boot do.
- A deliberate driver removal is undone unless `kiosk-wifi-reload.service` is masked.
- The recipe's name now covers two jobs, and `kiosk-netcheck` gains one behaviour: clearing the count.
- The deadline and restart paths do not meet the 60 s of TST011<!-- Restart to the panel -->; they serve "never stranded".
- The claim against the real bus fault rests on the soak of real boots, not on the injected end state.
