# How the image is built

BitBake builds the image; kas tells it what to build from. Each board has one entry point,
`kiosk-<machine>.yaml` at the repository root, which includes the shared image,
[`includes/kiosk.yaml`](../includes/kiosk.yaml). `just build` is the one command, and this repository's own layer,
`meta-wisekiosk/`, sits on top of pinned upstream layers. This document is written for someone who
has not used Yocto: it assumes you know what a compiler and a package are, and nothing else.

A board's file holds its `machine:` and only what that board needs (the Zero W's `kiosk-cpufreq`);
the Justfile names it from `BENCH_MACHINE`, which defaults to `raspberrypi0-wifi`. A bench job sets
`BENCH_MACHINE` to the board's `machine=` tag, so what a job builds and tests follows the board; by
hand, set it in the environment: `BENCH_MACHINE=raspberrypi3-64 just build`.

## Layers

A **layer** is a directory with a `conf/layer.conf` in it. Inside it:

- `recipes-<category>/<name>/<name>_<version>.bb` — a **recipe**, the instructions for building one
  piece of software.
- `recipes-<category>/<name>/<name>_%.bbappend` — a **bbappend**, a fragment that adds to a recipe
  another layer defines. BitBake parses the `.bb`, then every `.bbappend` that matches its name in
  layer-priority order. The `%` matches any version.
- `classes/*.bbclass` — logic a recipe or the image can `inherit`.
- side directories such as `files/`, holding the loose files a recipe installs.

The image is the union of every enabled layer. `meta-wisekiosk/` holds both kinds: the `kiosk-*`
recipes are this repository's own, and the bbappends adjust software that poky, meta-raspberrypi or
meta-autonomos already package. A recipe that fails is this repository's code; a bbappend that fails
usually means the upstream recipe under it changed. Each module of the layer has a README of its own,
listed in [`README.md`](README.md).

Nothing in this repository outside `meta-wisekiosk/` is a layer, and BitBake reads none of it.

### Layer priority

`meta-wisekiosk/conf/layer.conf` sets `BBFILE_PRIORITY_wisekiosk = "10"`. Upstream's
`autonomos-core` is 6, `autonomos-raspberrypi` 7 and the Raspberry Pi BSP layer `raspberrypi` 9 —
collection names, which `bitbake-layers show-layers` prints and which drop the `meta-` of the
directory names. Higher wins:

- where two layers carry a `.bb` for one recipe at one version, the higher layer's file is used;
- where two layers carry a `.bbappend` for one recipe, both apply, this layer's last;
- `FILESPATH`, the search order for `file://` entries in `SRC_URI`, follows the same order, so a
  file present in both layers resolves to this layer's.

Priority settles conflicts only; every enabled upstream layer still does its work.

## What kas does

`kas-container build kiosk-<machine>.yaml`, which `just build` runs, does this in order:

1. **Reads the config chain.** `kiosk-<machine>.yaml` includes `includes/kiosk.yaml`, which includes
   `includes/base.yaml` and `includes/platforms/raspberrypi.yaml`; `includes/base.yaml` includes
   `includes/rauc.yaml`. kas merges them; dictionaries merge key by key, which is how
   `includes/platforms/raspberrypi.yaml` adds a second layer to the `meta-autonomos` repository that
   `includes/base.yaml` declares.
2. **Clones every entry under `repos:`** into the gitignored `sources/`, each at its pinned `commit:`.
3. **Applies patches** a repository entry lists under `patches:`.
4. **Writes `build/conf/bblayers.conf`** from each repository's `layers:` key. A repository with no
   `layers:` key contributes its own root as one layer.
5. **Writes `build/conf/local.conf`** from `machine:`, `distro:` and every `local_conf_header:`
   block, concatenated — ordinary BitBake assignments.
6. **Runs `bitbake core-image-base`**, the `target:`.

`uv run --locked kas-container checkout kiosk-<machine>.yaml` stops after the fifth step, which is the fast way
to see what a config change produced.

**kas merges `local_conf_header` by block name, and the top-level file wins.** A block named the
same as one in another file of the chain is discarded with no warning, and its variables never reach
BitBake. Every block name is unique across the chain.

## The pinned repositories

Every upstream repository is pinned by commit: a floating branch would make a rebuild's difference
unattributable. Every commit a pin names is pushed and fetchable by someone who is not the author: an
unpushed pin builds on one host and nowhere else. The pins live in three files — most in `includes/base.yaml`, meta-rauc in
`includes/rauc.yaml`, and meta-raspberrypi, meta-lts-mixins and meta-rauc-community in
`includes/platforms/raspberrypi.yaml`; `grep -rn 'commit:' includes/` lists them. Renovate proposes
each bump: [`renovate.json`](../renovate.json) reads the `commit:` pins, and the app's `SRCREV` in
`wisekiosk-src.inc`, and the kernel's `SRCREV_machine` and `LINUX_VERSION` in
`meta-wisekiosk/recipes-kernel/linux/linux-raspberrypi_6.12.bbappend`, by regex for the self-hosted
Renovate in `WisewareOrg/wise-renovate`, which keeps one pull request per pin that is behind. Those
pull requests merge through the merge queue, gated by the bench's build of the queued commit
([`testing.md`](testing.md)); the `poky` and `meta-webkit` pins share one
([What a rebuild costs](#what-a-rebuild-costs)).

`meta-autonomos` supplies the `autonomos` distro (systemd as init, the ext4 sizing), the
`autonomos-rauc.bbclass` that sets the RAUC *compatible* string, the RAUC bundle recipe, and the
Raspberry Pi platform layer. `includes/base.yaml` declares it with its `meta-autonomos-core` layer
and the patch below; `includes/platforms/raspberrypi.yaml` adds `meta-autonomos-raspberrypi`. Its
identifiers are not renamed, for the reason in [`updates.md`](updates.md) §"The one-way lock".

Fetches use `https://`: `git.openembedded.org` and `git.yoctoproject.org` sit behind a proxy that
serves HTTP and HTTPS only and refuses the `git://` port.

### Bumping a pin

1. Edit the `commit:` in its include file.
2. `uv run --locked kas-container checkout kiosk-<machine>.yaml`. kas re-clones and re-applies every
   patch; a patch that does not apply fails here, which means upstream touched a patched file.
3. Regenerate such a patch against the new upstream commit with `git format-patch` into
   `patches/<repo>/`, keeping its header's reason and upstream status.

A bump of poky to a new release series also moves the hash-equivalence server's own clone (below):
check it out at the new pin and restart `bitbake-hashserv.service` before building against it.

## Changes to upstream

One change cannot be expressed from a downstream layer and is a patch,
`patches/meta-autonomos/0002-wpa-supplicant-stop-baking-credentials.patch`. Upstream's
`wpa-supplicant_%.bbappend` writes `WIFI_SSID` and `WIFI_PSK_HASH` into `/etc/wpa_supplicant.conf` at
build time, which makes one image per site and puts that site's wireless credentials in every update
bundle. A bbappend of this layer cannot undo it: bbappend bodies concatenate, so a second one runs
after upstream's, never instead of it, and `BBMASK` on the file would also drop the configuration
file it installs. The patch turns that body into a no-op, and its header records whether it suits
upstream.

A patch's header records what makes the change inexpressible from a downstream layer and whether it
suits upstream, and the patch applies to the pinned upstream checkout against upstream's files as
upstream writes them.

Every other change is a bbappend or a file this layer shadows. The general escape hatch for "the
recipe is fine but one of its input files is wrong" is `FILESEXTRAPATHS:prepend`: its directory is
searched ahead of the recipe's own, so a `file://` name the recipe asks for resolves to this layer's
copy, and the recipe never changes. The Wi-Fi unit is shadowed that way
([`recipes-connectivity/wpa-supplicant`](../meta-wisekiosk/recipes-connectivity/wpa-supplicant/README.md)).
A shadowed file is invisible in the recipe being read; after a change near the Wi-Fi unit, the
built rootfs is the thing to read (the Zero W's here):

```sh
debugfs -R "cat /etc/systemd/system/wpa_supplicant.service" \
  build/tmp-raspberrypi0-wifi/deploy/images/raspberrypi0-wifi/core-image-base-raspberrypi0-wifi.rootfs.ext4
```

## The WiseKiosk application

The image builds the application from source, both halves at one pinned commit, offline and with
nothing generated committed: the API client and types are generated from the pinned commit on every
build, and the Go module list and npm shrinkwrap are derived from the pin at build entry. How is
[`recipes-wisekiosk/wisekiosk`](../meta-wisekiosk/recipes-wisekiosk/wisekiosk/README.md); the
Node.js the frontend build runs on is
[`recipes-devtools/nodejs`](../meta-wisekiosk/recipes-devtools/nodejs/README.md).

## Setting up a build host

`kas-container` runs the build in a container, so a working Docker is the first prerequisite. The
flash and update paths also need `git`, `debugfs` (`e2fsprogs`) and `openssl`. What the CVE scan
needs is [`security.md`](security.md) §"What is scanned and where".

The repository's own Python tooling — PyYAML and pytest for the prechecks, and kas with its
`kas-container` — installs with `uv sync` into `.venv/` at the repository root, pinned in
`pyproject.toml` and `uv.lock`. The Justfile uses that `.venv` when it exists, since `just` reads no
shell startup file; each tool refuses rather than skips when its prerequisite is missing.

The rest of the toolchain comes from mise, pinned in `mise.toml` and locked in `mise.lock`: `just`,
`uv`, the prebuilt Python the `.venv` is built on, and the tools the checks run. The repository's own CI jobs install the same
versions through `jdx/mise-action`; the `wise-ci` job installs uv through the shared workflow at the
`mise.toml` version, which `tests/prechecks/test_ci_toolchain.py` holds equal. `mise.toml` also hands uv the path of mise's Python, so `uv sync`
and every `uv run` build the `.venv` on it and rebuild one left on another Python. A build host needs
mise with its shims first on `PATH`, the bench's service included, and installs the toolchain once
per checkout:

```sh
mise trust
mise install
```

The kas in `uv.lock` is the kas the build uses: its `kas-container` runs the kas image of its own
version. Renovate proposes a kas release like any other locked dependency; a new kas is a new build
container, so a kas bump is proven with a full build.

**The shared sstate cache and downloads.** Every build on a host shares one `SSTATE_DIR` and one
`DL_DIR`, which the bench's `bench.env` names and `bench exec build --` sets for every build recipe.
`tools/kas-run.sh` refuses to start unless both name existing directories, so a build never falls
back to an empty cache in its own checkout's `build/`.

**The shared hash-equivalence server.** `tools/kas-run.sh` refuses to start without one
`bitbake-hashserv` per host, shared by every build on it (the Yocto manual's "Setting up a Hash
Equivalence Server"). A `--user` service runs without a login session only with linger enabled:

```sh
loginctl enable-linger "$USER"
mkdir -p ~/.local/share/bitbake-hashserv ~/.config/systemd/user
git clone --no-checkout <poky url> ~/.local/share/bitbake-hashserv/poky
git -C ~/.local/share/bitbake-hashserv/poky checkout --detach <poky commit>
```

with the `poky` `url:` and `commit:` from [`includes/base.yaml`](../includes/base.yaml), and this as
`~/.config/systemd/user/bitbake-hashserv.service`:

```ini
[Unit]
Description=BitBake hash equivalence server shared by every build on this host

[Service]
Type=simple
ExecStart=/usr/bin/python3 %h/.local/share/bitbake-hashserv/poky/bitbake/bin/bitbake-hashserv --bind unix://%h/.local/share/bitbake-hashserv/hashserv.sock --database %h/.local/share/bitbake-hashserv/hashserv.db
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
```

```sh
systemctl --user daemon-reload
systemctl --user enable --now bitbake-hashserv.service
```

`tools/kas-run.sh` mounts `~/.local/share/bitbake-hashserv` read-only at `/hashserv` in the build
container.

## Building

```sh
just build    # kas fetches sources/, applies the patches, builds core-image-base
```

`just build` runs [`tools/kas-run.sh`](../tools/kas-run.sh) under `bench exec build --`, in the builder's
tree at the committed `HEAD`; uncommitted edits are never built. `kas-run.sh` writes the build inputs derived
from the tree — the build stamp below, the Go module list and the shrinkwrap — and then runs
`uv run --locked kas-container`, the launcher of the kas `uv.lock` pins in that tree. Build with
`just build`, never `kas-container` directly: calling it directly skips the writers: on a fresh clone BitBake refuses to parse, and on a tree
that has built before it builds against the previous run's commit, which the reproducibility gate
then refuses.

Nothing this tree can regenerate from what is already pinned is committed: the writers above produce it
at build entry and it is gitignored. A pin is never regenerable, so a pin (a layer commit,
`pyproject.toml`, `uv.lock`) is committed.

The first build clones every repository in the chain into `sources/`, several GB, before any
compiling starts. Builds on one host take turns through labgrid's place `build`, which `bench exec build --`
holds for as long as the command runs; `tools/kas-run.sh` takes no lock itself. A recipe never waits for a board while it holds `build`: a job takes `build` while it holds its board, so the other order deadlocks against a job. A recipe that needs both fetches what it needs from the build inside the `build` hold, releases it, then takes the board. `just flash`
copies what it needs from the builder's `build/` into this checkout's `build/fetched/` within that hold, and
releases it before any board step.

Every target recipe compiles through poky's `ccache` class and keeps its cache under `SSTATE_DIR`,
bounded per recipe by `CCACHE_MAXSIZE` in `includes/kiosk.yaml`, so builders that share an sstate
share it. `CCACHE_DISABLE = "1"` turns it off for a recipe; `bitbake -c cleanall` empties a recipe's
store for every builder.

`includes/kiosk.yaml` inherits `buildhistory`, so a branch whose `poky` pin is behind the host's last
build fails on a package version going backwards, and leaves buildhistory so the next build on the
newer pin fails too. Merge `origin/main` into such a branch before building it.

## What a rebuild costs

BitBake rebuilds every task whose signature a change reaches, and WPE WebKit is by far the largest
of them. So what a change costs is decided by whether it reaches WebKit's dependency closure —
WebKit itself or anything it builds against. A change that does is a rebuild of hours, decided before
it is started, not discovered afterwards. The common cases:

- **WebKit alone**: a change to webkit's `PACKAGECONFIG`, to a WebKit recipe that its build tasks
  read, or a bump of the `meta-webkit` pin.
- **WebKit and what it builds against**: a change to `DISTRO_FEATURES` or `MACHINE_FEATURES`; a
  bump of the `poky` pin, which carries WebKit's toolchain, C library and build dependencies; a
  change to systemd, which WebKit links for its journald logging (so a `systemd_%.bbappend` is never
  cheap); and a change to ICU's data
  ([`recipes-support/icu`](../meta-wisekiosk/recipes-support/icu/README.md)).
  [`renovate.json`](../renovate.json) groups the `poky` and `meta-webkit` bumps into one pull request
  so the two ride one rebuild; `meta-openembedded` reaches WebKit through one leaf, `brotli`, and
  moves on its own.
- **The SBOM and vulnerability tasks alone**: a change only they read, such as `CVE_PRODUCT` on
  `wpewebkit`
  ([`recipes-browser/wpewebkit`](../meta-wisekiosk/recipes-browser/wpewebkit/README.md)). No WebKit
  build task reads it, so WebKit does not rebuild; the recipe's SBOM and VEX tasks
  rerun, and the image's `do_rootfs` and every task after it; the rebuilt bundle reaches a board only
  when it is installed.

The first two are a rebuild of hours on a build host, so each is decided before starting, not
discovered afterwards. `includes/kiosk.yaml` holds WebKit's own build levers: no debug information
(`DEBUG_FLAGS:remove:pn-wpewebkit`) and its own `PARALLEL_MAKE` (§"How many jobs a build runs").

Cheap to rebuild is not the same as reaching a board. The `config.txt` knobs (`GPU_MEM`, HDMI,
overscan, UART) and the kernel's `PREFERRED_VERSION` are outside WebKit's dependency closure and
rebuild quickly, but `config.txt` sits on the partition an update never writes:
[`updates.md`](updates.md) §"The shared /boot".

## How many jobs a build runs

Each build host sizes its own build when bitbake parses; no tracked file names a task or job count.

- **Every recipe but WebKit** takes poky's defaults: `BB_NUMBER_THREADS` tasks at once, each running
  `PARALLEL_MAKE` jobs, both the CPU count bitbake's process may use (`bitbake.conf`). Bitbake starts no
  new task while memory stall exceeds `BB_PRESSURE_MAX_MEMORY` (`includes/kiosk.yaml`).
- **WebKit** runs one compile job per real core its build may use, fewer when RAM plus swap cannot
  hold `WEBKIT_RAM_PER_JOB` for each, and never fewer than one. Bitbake's memory check does not reach
  these jobs: they run inside one task. Swap counts as room for jobs, and memory already in use is
  not subtracted, because idle resident memory moves to swap without stalling the compile; a host
  whose resident memory is busy can stall where the rule allows a job.
- **The cores and memory are the build's own.** Cores are counted within the CPU affinity, from each
  CPU's `core_cpus_list`, and no more than the CPU quota (`cpu.max`) allows. RAM and swap are
  `/proc/meminfo`'s, capped by every `memory.max` and `memory.swap.max` on the build's cgroup and the
  ancestors it can see, so a build in a container or a resource-limited slice is sized to its limits.
  [`meta-wisekiosk/lib/wisekiosk`](../meta-wisekiosk/lib/wisekiosk/README.md) computes it.

`WEBKIT_RAM_PER_JOB` is what one WebKit compile job adds at the compile's peak: from a cold build's
buildstats, the highest memory plus swap in use during WebKit's `do_compile`, less what was in use
when it started, divided by its job count. That is less than WebKit's largest single compiler process,
because the heaviest jobs do not all peak at once. It is a property of WebKit's code, remeasured when a
WebKit bump changes its heaviest sources.

`PARALLEL_MAKE` is outside every task hash, so a host's count never costs it sstate. A host that needs
another count sets it outside the tree: kas passes `BB_NUMBER_THREADS` and `PARALLEL_MAKE` through
from the environment, and these defaults then stand aside. WebKit's own count has no such override.
Why the counts are computed rather than set, and the alternatives weighed, is
[ADR 0005 rev 1](decisions/0005-size-each-build-to-its-host.md).

## What commit an image was built from

Every slot carries `/etc/buildinfo`, written by poky's `image-buildinfo` class
(`INHERIT += "image-buildinfo"`). The class asks git for each layer's branch and revision;
`meta-wisekiosk` is a subdirectory of this repository, so its line names this repository's HEAD:

```
meta-wisekiosk    = <branch>:<sha>
```

`grep ^meta-wisekiosk /etc/buildinfo` on a board names the source that built it.

`image-buildinfo` reads git inside `do_image` but hashes nothing it read, so a commit that touches
only docs or tooling would replay the previous build's stamp.
[`kiosk-buildinfo-cachesafe`](../meta-wisekiosk/classes/README.md) puts the commit in
`do_image[vardeps]`: a moved HEAD gives `do_image` a new signature, so `do_image`,
`do_image_ext4` and `do_image_complete` regenerate while `do_rootfs`, where the hours are, stays
cached. The commit is resolved on the host by
[`meta-wisekiosk/classes/write-build-rev.sh`](../meta-wisekiosk/classes/write-build-rev.sh), which `tools/kas-run.sh` runs
before its `kas-container` call, and read as a plain
assignment from the gitignored `meta-wisekiosk/conf/build-rev.inc`. Nothing is computed at parse
time, so every parse in every context reads the same bytes, and a build with no stamp fails the parse
with the class's own message. The class is reached through `IMAGE_CLASSES`, a deferred inherit, so
its append lands after `image.bbclass`'s on the same flag; `bitbake-dumpsig` on `do_image` shows
`KIOSK_BUILDINFO_REV` as its own entry with the host's commit as its value.

## The reproducibility gate

The stamp is a record: the class never fails a build, and writes `<unknown>` when git errors. The
guarantee is [`tools/reproducibility-gate.sh`](../tools/reproducibility-gate.sh), which every recipe
that puts an image on a board calls, and which refuses, with no override, unless:

- the working tree is clean by `git status --porcelain`, untracked files included — an untracked `.bb`
  is picked up by `BBFILES` and ships while the layer reads clean;
- HEAD is reachable from some ref on `origin`. It never fetches, and an unreachable `origin` refuses,
  because offline cannot be told from never pushed;
- where the caller holds the rootfs (`flash`), `/etc/buildinfo` names a 40-hex
  commit equal to HEAD. A `.raucb` cannot be read with `debugfs` and nothing binds one to a rootfs,
  so the install enforces the first two.

CI checks the tree but never builds an image. The bench runner builds every merge-queue entry and
runs the same gate on the rootfs before anything is installed ([`testing.md`](testing.md)), and a
card or a bundle shipped by hand passes the gate at the moment it ships, so an image on a board is
always one someone else can check out.
