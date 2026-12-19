# Vulnerabilities in the image

The exposure of this appliance is in the thousands of packages BitBake assembles into the rootfs — a
browser engine, a TLS library, an init system, a kernel — each pinned by an upstream recipe (the
kernel's version by this layer) and each ageing at its own pace. Static analysis of this
repository's own scripts sees none of that. This document is how the image's contents are matched
against published vulnerabilities
([ADR 0003 rev 2](decisions/0003-scan-the-image-with-sbom-cve-check.md)).

A scan is read by a person and decides nothing on its own; "Measured nothing" says when it fails.

## What is scanned and where

Every build writes the **SBOM**, a SPDX 2.2 archive (`.rootfs.spdx.tar.zst`), and the **VEX manifest**
(`.rootfs.json`), which carries the `CVE_STATUS` judgements, into
`build/tmp-<machine>/deploy/images/<machine>/`. `includes/kiosk.yaml` is the only place `vex` is
inherited. It also names `create-spdx`, which the distro inherits, so a bump of the distro or poky that stopped
inheriting it would not silently drop the SBOM.

`just audit` scans the build of the board named by `BENCH_MACHINE` with `sbom-cve-check`, pinned in
`uv.lock`. It runs in the bench's builder checkout, so it scans that checkout's build, and it takes
the build place like any other build recipe. The bench's host suite runs the recipe's body,
`just _audit`, on every build ([`testing.md`](testing.md)). `_audit` does not take the build place,
so do not run it by hand while a bench job may hold it. The summary goes to stdout; the full CSV is
written beside the SBOM as `.rootfs.cve.csv`.

The tool matches the SBOM against two git mirrors, the FKIE NVD mirror and cvelistV5. Read from its
source, it refreshes a mirror when the clone's newest commit is 20 hours old, measured from that
commit's date and not from the last fetch, and a failed refresh fails the scan, with no fallback to
the cached copy.

A scan needs:

- the network, for the first clone and each refresh;
- `git`;
- room for the CVE-data cache at `~/.cache/sbom_cve_check/databases` of the user running the job,
  shared by both boards and overridable with `SBOM_CVE_CHECK_DATABASES_DIR`;
- `zstd`, which `mise install` puts on the host with the rest of the toolchain ([`image.md`](image.md) §"Setting up a build host").

**The kernel's compiled sources.** `SPDX_INCLUDE_COMPILED_SOURCES`, set for the kernel in
`includes/kiosk.yaml`, makes the kernel's SPDX list a file of a type the debugsources holds, such as `.c`, `.h` or `.S`, only
when the debugsources names it. Files of other types, such as Makefiles, Kconfig and documentation, are
all listed, by poky's extension rule.
The kernel and every module are built with debug information, so the list covers vmlinux and each
shipped module ([`recipes-kernel/linux`](../meta-wisekiosk/recipes-kernel/linux/README.md) for how,
[ADR 0004 rev 2](decisions/0004-narrow-the-kernels-cve-findings-to-compiled-code.md) for the choice).
The tool's kernel filter marks a CVE `not_affected` ("Source code not compiled by config") when none of
the files the kernel CNA names for it (cvelistV5 `programFiles`) is listed.

## Reading the CVE report

The summary names the CVEs still open per build. The CSV has every finding, with a `status` of
`affected`, `under_investigation`, `not_affected`, `fixed` or the literal `None`. Still-vulnerable
means `affected` or `under_investigation`; the `statement` and `notes` columns tell a confirmed open
finding from an unjudged one. Fields carry commas and newlines, so read the CSV with a
CSV-aware tool.

A recipe whose CVE name does not match NVD's shows no findings, and no findings then does not mean
none. The engine's recipe names both products NVD files its CVEs under
([`recipes-browser/wpewebkit`](../meta-wisekiosk/recipes-browser/wpewebkit/README.md)); what stays
unmatched is under "What is not covered".

## How findings are handled

The scan is for awareness: a finding is not judged when it appears. The image takes its fixes from
upstream through Renovate: the Yocto LTS for its recipes, and the Raspberry Pi kernel's stable series
for the kernel, whose version this layer pins. Most findings open in a scan are fixes those branches
do not carry yet. A fix wanted sooner can be sent upstream, to the layer that owns the recipe.

An audit reads one scan of both boards against the board's exposure and records its outcome on its
issue. A finding is major when it is in CISA's Known Exploited Vulnerabilities catalog, or when it
is rated critical or high and can be reached through that exposure. Each major finding gets its own
issue.

## CVE_STATUS

`CVE_STATUS` is the human judgement. The tool reads it from the VEX manifest. It is set in the recipe
or bbappend that owns the package, never in a config fragment: a reason keyword
(`cpe-stable-backport`, `not-applicable-config`, `vulnerable-investigating`, …), which poky's
`cve-check-map.conf` maps to a status, and a sentence saying why. The sentence is what lets the next
reader tell a considered judgement from a wave-through. A `CVE_STATUS` outranks a patch that later
fixes the same CVE, so a judgement of a finding the LTS later fixes outlives the fix.

## Measured nothing

A scan that completes exits 0 whether or not it found anything. Missing input, a failed download and
a missing `zstd` each exit non-zero, observed on the pinned tool:

| Case | Exit |
|---|---|
| findings present | 0 |
| SBOM path missing | 2 |
| VEX manifest path missing | 2 |
| CVE data cannot be downloaded | 1 |
| `zstd` not on `PATH` | 1 |
| SBOM whose documents list no packages | 0, with an empty summary and a CSV of only its header |

The host-suite test rests on that exit status, so a release of the tool that changes it reopens this
section. The last row exits 0 and reads clean.

## What is not covered

- The engine's CVEs NVD files only under Apple's names, covered by staying on the latest WPE stable
  release, which Renovate tracks through the `meta-webkit` pin.
- Recipes whose CVE name does not match NVD's ("Reading the CVE report").
- A kernel CVE whose affected files are only sources that leave no kernel debug information reads
  `not_affected` although the code is built: headers that leave no debug information, such as macros or
  code under a disabled `#if`, and code built outside the kernel's own debug information, such as the
  zImage decompressor, the EFI stub, the vDSO, `.c` files that only `#include` another, and
  tracepoint-definition files.
- GitHub's advisory database.
- The Raspberry Pi kernel fork's version ranges.
- The application's own dependencies, which WiseKiosk's own CI scans.
- Whether a pinned recipe is behind upstream (#81 recipe currency).
