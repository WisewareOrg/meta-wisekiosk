# 0007 — Recover a WiFi chip that fails at boot by reloading its driver

**Status:** accepted
**Decided:** 2026-12-22 (#568 WiFi chip firmware recovery)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-22 — first written (#568 WiFi chip firmware recovery).

## Question

On a Pi 3A+, and by the same driver path a Zero W, the WiFi chip sometimes fails to take its firmware
at boot: brcmfmac logs `dongle image file download failed`, gives the chip back, and `wlan0` never
appears. The driver does not retry, and a board reached only over WiFi that nobody can power-cycle is
stranded. What action brings the chip back inside the same boot?

Criteria, fixed before any option was weighed:

- a boot with the fault has `wlan0` back inside the 60 s of TST011<!-- Restart to the panel -->;
- a healthy boot is unchanged;
- the action needs no board-specific hardware knowledge and no kernel rebuild.

## Options

- Unload brcmfmac together with the modules that hold it, and load it again.
- Bind the SDIO functions again through `/sys/bus/sdio/drivers/brcmfmac/bind`.
- Rebind the SoC's SD host controller.
- Carry a downstream brcmfmac patch that retries the download.
- Toggle the chip's `WL_ON` line from userspace.

## Method

Engineering judgement against the criteria for each option, and testing of the chosen option on a
bench Pi 3A+ and Zero W with the fault injected at the chip's firmware download (extrapolation from the
field boot below).

## Evidence

Measured on the bench, 2026-12-22 (#568 WiFi chip firmware recovery):

- A real fault boot ran 6401 s with the supplicant failing every 95 s and no `wlan0`.
- Unloading with its holders and loading again brought `wlan0` back in about 2 to 4 s on both boards.
- Unloading without its holders fails "in use" whenever the vendor module is loaded, so it is a
  constraint of the first option, not an option of its own.
- Binding the functions needs their names and the order the kernel probes them in; the reload re-probes
  both in the kernel's order.
- The host controller's platform-device name differs per SoC, and nothing in the evidence shows a rebind
  is needed.
- The repository carries only upstream kernel commits, and a patch rebuilds the kernel.
- `WL_ON` is a board-specific GPIO owned by the GPU firmware.

## Decision

Reload brcmfmac with its holders. It meets all three criteria on both boards with the least hardware
knowledge, and it needs no kernel change. It accepts that a fault a reload cannot clear is not recovered
by this action; ADR 0009 rev 1 holds the answer for that case.

## Reopen if

A reload leaves the chip down on a real fault that rebinding the host controller clears.
