# How the image is built

BitBake builds the image; kas tells it what to build from. Each board has one entry point,
`kiosk-<machine>.yaml` at the repository root, which includes the shared image,
[`includes/kiosk.yaml`](../includes/kiosk.yaml). `just build` is the one command, and this repository's own layer,
`meta-wisekiosk/`, sits on top of pinned upstream layers. This document is written for someone who
has not used Yocto: it assumes you know what a compiler and a package are, and nothing else.

A board's file holds its `machine:` and only what that board needs (the Zero W's `kiosk-cpufreq`);
the Justfile names it from `BENCH_MACHINE`, which defaults to `raspberrypi0-wifi`. The Jenkins pipeline sets
`BENCH_MACHINE` for each board type it builds ([`testing.md`](testing.md) §"Running it"); by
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

`kas build kiosk-<machine>.yaml`, which `just build` runs through `tools/kas-run.sh`, does this in order:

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

`tools/kas-run.sh checkout kiosk-<machine>.yaml` stops after the fifth step, which is the fast way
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
pull requests merge through the merge queue, gated by the Jenkins build of the queued commit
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
2. `tools/kas-run.sh checkout kiosk-<machine>.yaml`. kas re-clones and re-applies every
   patch; a patch that does not apply fails here, which means upstream touched a patched file.
3. Regenerate such a patch against the new upstream commit with `git format-patch` into
   `patches/<repo>/`, keeping its header's reason and upstream status.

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

## The build environment

[`build-env/Dockerfile`](../build-env/Dockerfile) defines everything a build uses from its host: `kas`, the compiler,
Python, Go and the other tools BitBake and the build-input writers call. It is the kas project's image with a few
packages added, and the one place that pins `kas`. Every image it is made from is named by digest. Its Debian packages, the
kas image's own included, come from the snapshot.debian.org archive of the one day `DEBIAN_SNAPSHOT` names, so two builds of
one definition hold the same tools. Renovate moves that day to the date of Debian's newest image, which brings Debian's
security updates.

**A build by hand** needs a machine with git and Docker, and a signing key of its own. From a
fresh clone, make the key once, then build:

```sh
tools/build-env.sh tools/rotate.py keygen local/keys/kiosk-2027
tools/kas-run.sh build kiosk-raspberrypi0-wifi.yaml
```

The key's directory is the one the `Justfile`'s `fleet-key` names ([`updates.md`](updates.md) §"The signing key"). An image built with
your own key updates only boards flashed with it. `just build` is the same command where `just` is installed.

[`tools/kas-run.sh`](../tools/kas-run.sh) runs `kas` directly when it is already in the build environment. Anywhere
else it starts that environment first, through [`tools/build-env.sh`](../tools/build-env.sh), which builds the image for the
calling user and runs the command in a container that has the checkout mounted at its own path. Rootless Docker maps user ids
another way and is not supported. A Jenkins agent is the build environment (the `agent` stage of the same Dockerfile adds the
program that connects it to Jenkins, and the cache server's client), so nothing there starts a container or holds a Docker socket.

**A run in another environment stops.** Each image carries a copy of the `build-env/` it was built from, and
[`tools/check-build-env.sh`](../tools/check-build-env.sh) compares it with the checkout's, printing what differs. `kas-run.sh`
runs it before anything else, and the pipeline runs it on every agent as soon as the commit is checked out. A pull request that
changes `build-env/` is covered in [`testing.md`](testing.md) §"Changing the build environment".

BitBake runs on the image's own Python: `kas-run.sh` unsets `VIRTUAL_ENV` and runs `kas` with a `PATH` of the system
directories only, so neither the project's `.venv` nor mise's tools reach BitBake.

**The environment variables.**

| Variable | Meaning |
|---|---|
| `SSTATE_DIR`, `DL_DIR` | The build's shared sstate cache and downloads, each an existing directory. By hand, one left unset is made under `~/.cache/meta-wisekiosk`. In the build environment both are required: `kas-run.sh` refuses to start otherwise, so a build never falls back to an empty cache in its own checkout's `build/`. |
| `SSTATE_MIRRORS` | Optional: the site's sstate mirror. [`includes/base.yaml`](../includes/base.yaml) lists it under kas's `env:`, which hands it to BitBake when it is set. |
| `BB_NUMBER_THREADS`, `PARALLEL_MAKE` | Optional: the task and job counts of a host that needs other than the build's own (§"How many jobs a build runs"), handed to the container by `tools/build-env.sh` and on to BitBake by kas. |
| `BB_HASHSERVE` | Optional: the site's hash-equivalence server, handed to BitBake the same way. |
| `SOURCE_MIRROR_URL` | Optional: the site's source mirror, an HTTP directory. A build looks there for each source by its file name, then upstream. Handed to BitBake the same way. |
| `BENCH_MACHINE` | Optional: the board type the `Justfile`'s recipes act on, as the top of this page says. `tools/kas-run.sh` does not read it: the kas file it is given names the board. |
| `PIPELINE_KEYS_DIR` | Optional: the signing keys, where they are outside the checkout. `kas-run.sh` links it at `local/keys` ([`updates.md`](updates.md) §"The signing key"). |

A cache server therefore supplies sstate through `SSTATE_MIRRORS`, sources through `SOURCE_MIRROR_URL` and hash
equivalence through `BB_HASHSERVE`. On the Jenkins `yocto` agent, `tools/cache-push.sh` uploads the finished build's
sstate and downloads to it ([`testing.md`](testing.md) §"Running it"). With none of them set, a build uses `SSTATE_DIR`
and `DL_DIR` alone, and fetches from upstream. Setting any of them changes no task's signature.

**What the source mirror holds.** With `SOURCE_MIRROR_URL` set, a build that fetches a Git source also writes a tarball
of its one pinned commit to `DL_DIR`, and a build that finds that tarball on the mirror clones nothing. BitBake can also
make a tarball of a whole repository, but its name stays the same as the repository grows, so a server that never
replaces a file would keep the first one, and the kernel's is gigabytes. A file from the mirror is checked against the recipe's
checksum like one from upstream; a Git tarball has no checksum of its own, only the commit it must hold.

Two things a build fetches do not come from the mirror, so a build in a fresh checkout still needs the network: the
upstream layers, which kas clones, and the backend's Go modules. The script that lists those modules downloads them from
the Go proxy as the build starts, and the cache server's flat directory cannot hold files that share a name.

**What `tools/cache-push.sh` reads.** It skips the upload when `BAKERY_SERVER` is unset. Otherwise it needs
`BAKERY_ORG` and `BAKERY_PROJECT`, `SSTATE_DIR` and `DL_DIR`, the write key in `/bakery-secrets/write-key`, and `bakery` on `PATH`.
A failed upload is logged and does not fail the run, so a wrong setting shows only in the log.

## The repository's tools

The checks, the suites and the board recipes run outside BitBake, on tools of their own. The Python ones, PyYAML and
pytest among them, install with `uv sync` into `.venv/` at the repository root, pinned in `pyproject.toml` and
`uv.lock`. The Justfile uses that `.venv` when it exists, since `just` reads no shell startup file; each tool refuses
rather than skips when its prerequisite is missing. The flash and update paths also need `git`, `debugfs` (`e2fsprogs`), `openssl` and,
for `just kiosk-install`, `nginx`, which the build environment has. What the CVE scan needs is
[`security.md`](security.md) §"What is scanned and where".

The rest come from mise, pinned in `mise.toml` and locked in `mise.lock`: `just`, `uv`, the prebuilt Python the
`.venv` is built on, and the tools the checks run. CI installs the same versions through `jdx/mise-action`.
`mise.toml` also hands uv the path of mise's Python, so `uv sync` and every `uv run` build the `.venv` on it and
rebuild one left on another Python. A machine that runs them needs mise with its shims first on `PATH`, and installs
the toolchain once per checkout:

```sh
mise trust
mise install
```

## Building

```sh
just build    # kas fetches sources/, applies the patches, builds core-image-base
```

`just build` runs [`tools/kas-run.sh`](../tools/kas-run.sh) in the checkout it is called from. `kas-run.sh`
writes the build inputs derived from the tree — the build stamp below, the Go module list and the
shrinkwrap — and then runs `kas`. Build with `just build`, never `kas` directly: calling it directly
skips the writers: on a fresh clone BitBake refuses to parse, and on a tree
that has built before it builds against the previous run's commit, which the reproducibility gate
then refuses.

Nothing this tree can regenerate from what is already pinned is committed: the writers above produce it
at build entry and it is gitignored. A pin is never regenerable, so a pin (a layer commit,
`pyproject.toml`, `uv.lock`) is committed.

The first build clones every repository in the chain into `sources/`, several GB, before any
compiling starts. `kas-run.sh` takes no lock, so two builds in one checkout are the caller's to keep apart;
each Jenkins agent builds in its one `kiosk-tree` ([`testing.md`](testing.md) §"Running it"). `just flash` builds the image, then
flashes it from `build/`.

Every target recipe compiles through poky's `ccache` class and keeps its cache under `SSTATE_DIR`,
bounded per recipe by `CCACHE_MAXSIZE` in `includes/kiosk.yaml`, so builders that share an sstate
share it. `CCACHE_DISABLE = "1"` turns it off for a recipe; `bitbake -c cleanall` empties a recipe's
store for every builder.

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
before its `kas` call, and read as a plain
assignment from the gitignored `meta-wisekiosk/conf/build-rev.inc`. Nothing is computed at parse
time, so every parse in every context reads the same bytes, and a build with no stamp fails the parse
with the class's own message. The class is reached through `IMAGE_CLASSES`, a deferred inherit, so
its append lands after `image.bbclass`'s on the same flag; `bitbake-dumpsig` on `do_image` shows
`KIOSK_BUILDINFO_REV` as its own entry with the host's commit as its value.

## The reproducibility gate

The stamp is a record: the class never fails a build, and writes `<unknown>` when git errors. The
guarantee is [`tools/reproducibility-gate.py`](../tools/reproducibility-gate.py), which
`just flash` calls, and which refuses, with no override, unless:

- the working tree is clean by `git status --porcelain`, untracked files included — an untracked `.bb`
  is picked up by `BBFILES` and ships while the layer reads clean;
- HEAD is reachable from some ref on `origin`. It never fetches, and an unreachable `origin` refuses,
  because offline cannot be told from never pushed;
- the rootfs's `/etc/buildinfo` names a 40-hex commit equal to HEAD.

`just kiosk-install` and `just rotate run` run no gate. Jenkins installs only what it built from a checkout of
GitHub, where the host suite checks that the rootfs names that commit ([`testing.md`](testing.md)); a bundle
installed by hand from someone's own checkout is on that person to have committed and pushed.
