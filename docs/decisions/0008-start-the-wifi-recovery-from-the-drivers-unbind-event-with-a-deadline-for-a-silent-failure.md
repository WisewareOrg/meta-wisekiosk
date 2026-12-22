# 0008 — Start the WiFi recovery from the driver's unbind event, with a deadline for a silent failure

**Status:** accepted
**Decided:** 2026-12-22 (#568 WiFi chip firmware recovery)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-22 — first written (#568 WiFi chip firmware recovery).

## Question

The recovery of ADR 0007 rev 1 needs something to start it when a boot's WiFi chip has failed. What
starts it?

Criteria, fixed before any option was weighed:

- a boot with the fault starts it early enough to have `wlan0` back inside the 60 s of TST011<!-- Restart to the panel -->;
- a healthy boot never starts it;
- it does not depend on the wording of log lines;
- it covers a failure that sends no event.

## Options

- The driver's `unbind` event for the chip's SDIO function, plus a deadline after boot for a failure
  that sends none.
- A deadline alone.
- A match on the kernel's failure message in the journal.
- A start from inside the network check's poll.
- A per-machine deadline.

## Method

Engineering judgement against the criteria, and testing of the event and the deadline on bench boots of a
Pi 3A+ and a Zero W with the fault injected.

## Evidence

Measured on the bench, 2026-12-22 (#568 WiFi chip firmware recovery):

- brcmfmac sends the `unbind` on its own failure path, and a start from it ran in the same boot as the
  failure.
- A deadline alone adds 25 to 30 s to the observed fault, against 9 s of margin on the Zero W.
- Two starts that the failure produced were not options, because they do not work: `OnFailure=` on the
  `wlan0` device job never fires (a device job that times out does not fail the device unit) and adds the
  90 s device timeout; a boot-started unit that waits for `wlan0` absorbs the `unbind` start into its
  wait.
- The kernel's message text changes between kernel versions.
- The network check's loop owns the slot-health decision, and a driver retry inside it changes its
  timeline for every boot.
- A per-machine deadline adds an override for failure modes nobody has seen.

## Decision

Start on the `unbind` event, and add a deadline after boot for a failure that sends no event. Only that
pair is early enough and covers a silent failure, and neither half reads log text. It accepts a deadline
that misses the 60 s of TST011<!-- Restart to the panel --> on a silent failure.

## Reopen if

A failure mode is found that sends no `unbind` and leaves `wlan0` present but unusable at the deadline, or
a board's margin makes the deadline too late for it.
