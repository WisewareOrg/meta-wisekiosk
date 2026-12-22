# 0009 — Bound the WiFi recovery's restart so it can never loop the board

**Status:** accepted
**Decided:** 2026-12-22 (#568 WiFi chip firmware recovery)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-22 — first written (#568 WiFi chip firmware recovery).

## Question

When the reloads of ADR 0007 rev 1 do not bring the chip back, the board stays off the network. Should
the recovery restart the board, and under what bound?

Criteria, fixed before any option was weighed:

- no sequence of failures loops the board or leaves it needing hands;
- a failure the reloads cannot fix does not strand the board;
- an image that never reached the network is not restarted into;
- a bump of RAUC or of the bootloader's script does not silently remove the bound.

## Options

- No restart.
- An unconditional reboot by systemd (`StartLimitAction=`, `FailureAction=`) or the hardware watchdog.
- A restart on every failed boot, leaving the bound to the bootloader's boot counters.
- A restart while the booted slot's counter is zero, without checking the other slot.
- Stop at counter zero and leave the case to the network check.
- Extend the network check to restart toward a proven fallback.
- A restart only toward a slot with an attempt left, bounded by the slot rule alone.
- The slot rule plus a count of recovery restarts that is added to before each restart and cleared when
  the board reaches its LAN.

## Method

Engineering judgement against the criteria, with sequences of failures walked through for each option, and
testing of the chosen option on bench boots with the fault injected, 2026-12-22 (#568 WiFi chip firmware
recovery).

## Evidence

- Without a restart the board is stranded, as the 6401 s boot of ADR 0007 rev 1 showed.
- Unconditional reboots cannot read the slot state, so they cannot be restricted to a slot with an
  attempt left.
- With a dead chip the counters of both slots run out, the bootloader's script resets both, and a restart on
  every failed boot loops between slots.
- Restarting at counter zero without checking the other slot can land on an image that never reached the
  network, or hit that reset.
- Stopping at counter zero for the network check: with a proven booted image it withholds good-marking and
  the board strands.
- Extending the network check to restart toward a proven fallback changes its policy for every boot without
  a LAN, so an access point down for three boots would roll the board back.
- The slot rule alone ends a chain only while RAUC's "good" matches the bootloader script's slot pick, an
  equivalence in a third-party layer that a bump would not prompt anyone to re-read.
- Variants of the count: a persistent "restarted last boot" marker strands the board after two faults in a
  row; clearing the count when `wlan0` returns clears nothing on a healthy boot, where the recovery never
  runs; clearing it on a give-up lets a dead chip restart the board repeatedly on every power-on.

## Decision

Restart once, only toward a slot the bootloader will boot with an attempt left, and keep a count of
recovery restarts that is cleared when the board reaches its LAN, so the count stops a chain even if the
slot rule's equivalence breaks. The two are one decision because the count exists only to cover the slot
rule's third-party premise. It accepts that a restart spends one boot attempt, which the next good-marked
boot gives back, and that a third failed boot in a row rolls the board back to the other slot.

## Reopen if

RAUC's "good" stops matching the bootloader's slot pick and a capped restart lands on a slot that does not
boot, or a board is found stranded with the count at its cap.
