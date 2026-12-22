# Architecture decision records

**Rev:** 1

An ADR records a choice that took a **trade study**: real alternatives, analysed against each other.
A decision that did not need that analysis is a convention, and belongs in the document that governs
its subject, not here. New ADR: copy
[`TEMPLATE.md`](TEMPLATE.md), take the lowest free number, and add it to the table.

**An ADR is versioned, not frozen.** Merged text is revisable, and a correction is a new rev rather
than a block appended to the old text. The rev is in the ADR's head, with one line per rev in its
*Revisions* section; prior text is in git. Nothing bounds when a rev is permitted — that is a
judgement call.

**A rev that changes what was chosen moves the `Decided` date with it**, because that date is when
the choice was taken, not when the work merged. A rev that changes only how the decision is stated
leaves it.

**A citation pins a rev** — `ADR NNNN rev M`, never bare, and a link to an ADR is titled the same
way. Revving an ADR therefore reaches every document citing it, each of which is then updated or
re-decided rather than left to age silently. A *Revisions* line pins the rev it names deliberately,
and is the one exemption. **Write an illustrative example with `NNNN`, never a live number** —
nothing distinguishes an example from a citation, so a real number in one is held to that ADR's
current rev and breaks when it revs.

**Supersession is expressed through revving.** The replacing ADR lands alongside, and the replaced
one takes a rev whose *Revisions* line records `superseded by ADR NNNN rev M` — wholly, with
`Status:` flipped, or in the named part. A decision simply gone is `deprecated`.

**Numbers are contiguous and reusable.** Where documents merge, the freed numbers return to the pool.
A number identifies a document rather than a moment: a squash commit on `main` naming one cannot be
amended, so a number in git history need not mean what it means here.

| # | Rev | Decided | Decision |
|---|---|---|---|
| [0001](0001-wpe-webkit-on-drm-with-our-own-launcher.md) | 2 | 2026-11-24 | Show the page with WPE WebKit on the kernel's DRM display, from a launcher of our own |
| [0002](0002-raspberry-pi-3a-plus-builds-as-raspberrypi3-64.md) | 1 | 2026-12-06 | Build the Raspberry Pi 3A+ as the 64-bit machine `raspberrypi3-64` |
| [0003](0003-scan-the-image-with-sbom-cve-check.md) | 2 | 2026-12-12 | Scan the image with `sbom-cve-check`, against the SBOM and `CVE_STATUS` of every build, on every bench build |
| [0004](0004-narrow-the-kernels-cve-findings-to-compiled-code.md) | 2 | 2026-12-13 | Narrow the kernel's CVE findings to the code it compiles, from the kernel's own debug information |
| [0005](0005-size-each-build-to-its-host.md) | 1 | 2026-12-15 | Size each build's parallelism to its host's cores and memory |
| [0006](0006-keep-the-network-settings-on-the-boot-partition-and-the-apps-settings-on-data.md) | 1 | 2026-12-19 | Keep the network settings on the boot partition and the app's settings on `/data` |
| [0007](0007-recover-a-wifi-chip-that-fails-at-boot-by-reloading-its-driver.md) | 1 | 2026-12-22 | Recover a WiFi chip that fails at boot by reloading its driver |
| [0008](0008-start-the-wifi-recovery-from-the-drivers-unbind-event-with-a-deadline-for-a-silent-failure.md) | 1 | 2026-12-22 | Start the WiFi recovery from the driver's unbind event, with a deadline for a silent failure |
| [0009](0009-bound-the-wifi-recoverys-restart-so-it-can-never-loop-the-board.md) | 1 | 2026-12-22 | Bound the WiFi recovery's restart so it can never loop the board |

## Revisions

- **rev 1** — 2026-11-25 — first written (#185 Evaluate WPE WebKit).
