# How the image is built

BitBake builds the image; kas tells it what to build from. Each board has one entry point,
`kiosk-<machine>.yaml` at the repository root, which includes the shared image,
[`includes/kiosk.yaml`](../includes/kiosk.yaml). `docker compose run --rm build` is the one command, and this repository's own layer,
`meta-wisekiosk/`, sits on top of pinned upstream layers. This document is written for someone who
has not used Yocto: it assumes you know what a compiler and a package are, and nothing else.

A board's file holds its `machine:` and only what that board needs (the Zero W's `kiosk-cpufreq`);
the Justfile names it from `BENCH_MACHINE`, which defaults to `raspberrypi0-wifi`. The Jenkins pipeline sets
`BENCH_MACHINE` for each board type it builds ([`testing.md`](testing.md) §"Running it"); by
hand, set it in the environment: `BENCH_MACHINE=raspberrypi3-64 docker compose run --rm build`.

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

`kas build kiosk-<machine>.yaml`, which `just build` runs, does this in order:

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

`docker compose run --rm build kas checkout kiosk-<machine>.yaml` stops after the fifth step, which is the fast way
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
2. `docker compose run --rm build kas checkout kiosk-<machine>.yaml`. kas re-clones and re-applies every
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

The image builds the application from source, both halves at one pinned commit, with nothing generated
committed: the API client and types are generated from the pinned commit on every build. How, and what
the compile downloads, is [`recipes-wisekiosk/wisekiosk`](../meta-wisekiosk/recipes-wisekiosk/wisekiosk/README.md); the
Node.js the frontend build runs on is
[`recipes-devtools/nodejs`](../meta-wisekiosk/recipes-devtools/nodejs/README.md).

## Setting up a build host

The image is built in a container that this repository defines: [`build-env/Dockerfile`](../build-env/Dockerfile) is the kas
project's image, pinned by digest, which holds `kas` and what BitBake needs from its host, plus the few tools it lacks.
So a build host is a machine with git and Docker, and the build needs a signing key. From a fresh clone, make a key once,
then build:

```sh
docker compose run --rm build just rotate keygen local/keys/<name>
docker compose run --rm build
```

What `<name>` is, and which boards take an image signed with your key, is [`updates.md`](updates.md) §"The signing key".
The service runs `just build` unless it is given another command, and every recipe or tool that builds is one:
`docker compose run --rm build <command>`. A linked worktree does not work
there, because its git directory is outside it.

[`compose.yaml`](../compose.yaml) mounts the checkout and keeps the caches in Docker volumes. The variables below that it hands
on, and `BUILDER_UID` and `BUILDER_GID` where your own user is not 1000 and 1000, come from the environment or from an untracked `.env`.
A Jenkins run starts no container: its agent must already hold what this one does.
kas gives BitBake a `PATH` of the system directories only, so neither the project's `.venv` nor mise's tools reach it.

Writing a card and updating a board run on your own machine, outside the container. There, `just flash`
needs `curl` 8.3 or later, `bzip2` and the `.venv` below, which holds `bmaptool`, and `just rotate run` needs `openssl`.
What the CVE scan needs is [`security.md`](security.md) §"What is scanned and where".

The Python tools the recipes, the prechecks and the suites use install with
`uv sync` into `.venv/` at the repository root, pinned in `pyproject.toml` and `uv.lock`. The Justfile uses
that `.venv` when it exists, since `just` reads no shell startup file; each tool refuses rather than skips
when its prerequisite is missing.

The rest of the toolchain comes from mise, pinned in `mise.toml` and locked in `mise.lock`: `just`,
`uv`, the prebuilt Python the `.venv` is built on, the `nginx` that
`just kiosk-install` serves a bundle with, and the tools the checks run. CI installs the same
versions through `jdx/mise-action`. `mise.toml` also hands uv the path of mise's Python, so `uv sync`
and every `uv run` build the `.venv` on it and rebuild one left on another Python. A machine that runs
them outside the container needs mise with its shims first on `PATH`, and installs the toolchain once per checkout:

```sh
mise trust
mise install
```

**The environment a build reads.**

| Variable | Meaning |
|---|---|
| `SSTATE_DIR`, `DL_DIR` | The build's shared sstate cache and downloads. `compose.yaml` sets both, to a volume or to the directory you name; the site sets them on a Jenkins agent. Unset there, a build uses BitBake's own, `sstate-cache` and `downloads` under `build/`. |
| `SSTATE_MIRRORS` | Optional: the site's sstate mirror. [`includes/base.yaml`](../includes/base.yaml) lists it under kas's `env:`, which hands it to BitBake when it is set. |
| `BB_HASHSERVE` | Optional: the site's hash-equivalence server, handed to BitBake the same way. |
| `SOURCE_MIRROR_URL` | Optional: the site's source mirror, an HTTP directory. A build looks there for each source by its file name, then upstream. Handed to BitBake the same way. |
| `NETRC_FILE` | Optional: a netrc file with the login of a mirror that needs one, readable by its owner only. kas hands it to BitBake. By hand the path is the container's: put the file at `local/netrc` and set `NETRC_FILE=/work/local/netrc`. |
| `PIPELINE_KEYS_DIR` | Every Jenkins agent sets it: the directory of the signing keys. A build by hand does not read it. The [`Jenkinsfile`](../Jenkinsfile) links it at `local/keys` ([`updates.md`](updates.md) §"The signing key"). |

A cache server therefore supplies sstate through `SSTATE_MIRRORS`, sources through `SOURCE_MIRROR_URL` and hash
equivalence through `BB_HASHSERVE`. On the Jenkins `yocto` agent, `tools/cache-push.sh` uploads the finished build's
sstate and downloads to it ([`testing.md`](testing.md) §"Running it"). With none of them set, a build uses `SSTATE_DIR`
and `DL_DIR` alone, and fetches from upstream. Setting any of them changes no task's signature.

**What the source mirror holds.** With `SOURCE_MIRROR_URL` set, a build keeps each Git source it fetches as a tarball of
the one pinned commit, and that is what is uploaded: BitBake's tarball of a whole repository keeps one name as the
repository grows, and the cache server never replaces a file. The mirror holds what BitBake's fetcher downloads. The
upstream layers, which kas clones, and the app's Go modules and npm packages, which its compile downloads, always come
from upstream.

**What `tools/cache-push.sh` reads.** It skips the upload when `BAKERY_SERVER` is unset. Otherwise it needs
`BAKERY_ORG` and `BAKERY_PROJECT`, `SSTATE_DIR` and `DL_DIR`, the write key in `/bakery-secrets/write-key`, and `bakery` on `PATH`.
A failed upload is logged and does not fail the run, so a wrong setting shows only in the log.

## Building

```sh
docker compose run --rm build    # kas fetches sources/, applies the patches, builds core-image-base
```

Before its command, the compose service writes the build stamp below, the one build input derived from the tree. On a
Jenkins agent the [`Jenkinsfile`](../Jenkinsfile) writes the same after its checkout. A `kas` run
without it is wrong: on a fresh clone BitBake refuses to parse, and on a tree that has built before it builds
against the previous run's commit.

Nothing this tree can regenerate from what is already pinned is committed: it is written before the build
and gitignored. A pin is never regenerable, so a pin (a layer commit,
`pyproject.toml`, `uv.lock`) is committed.

The first build clones every repository in the chain into `sources/`, several GB, before any
compiling starts. Nothing takes a lock, so two builds in one checkout are the caller's to keep apart;
each Jenkins agent builds in its one `kiosk-tree` ([`testing.md`](testing.md) §"Running it").

Every target recipe compiles through poky's `ccache` class and keeps its cache under `SSTATE_DIR`,
bounded per recipe by `CCACHE_MAXSIZE` in `includes/kiosk.yaml`, so builders that share an sstate
share it. `CCACHE_DISABLE = "1"` turns it off for a recipe; `bitbake -c cleanall` empties a recipe's
store for every builder.

## What a rebuild costs

BitBake rebuilds every task whose signature a change reaches, and WPE WebKit is by far the largest
of them. So what a change costs is decided by whether it reaches WebKit's dependency closure —
WebKit itself or anything it builds against. A change that does is a rebuild of hours, decided before
it is started. The common cases:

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

`includes/kiosk.yaml` holds WebKit's own build levers: no debug information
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
cached. The commit is read as a plain assignment from the gitignored
`meta-wisekiosk/conf/build-rev.inc`, written before the build ("Building", above). Nothing is computed at parse
time, so every parse in every context reads the same bytes, and a build with no stamp fails the parse
with the class's own message. The class is reached through `IMAGE_CLASSES`, a deferred inherit, so
its append lands after `image.bbclass`'s on the same flag; `bitbake-dumpsig` on `do_image` shows
`KIOSK_BUILDINFO_REV` as its own entry with the host's commit as its value.

The stamp is a record: the class never fails a build, and writes `<unknown>` when git errors. The host suite checks
that the rootfs names the commit Jenkins checked out ([`testing.md`](testing.md)). A bundle installed by hand from someone's own checkout is on that person to have
committed and pushed.

## What a build was made from

BitBake gives every task a signature: a hash over each variable, file and other task it is made from. Two builds'
signatures, compared, say why a task ran again. After each Build step, passed or failed, the
[`Jenkinsfile`](../Jenkinsfile) has `bitbake -S none` write a signature file for every task of the image and the update
bundle, and adds three files to the archive `records/<machine>.tar.gz`:

| File | What it holds |
|---|---|
| `signatures.txt` | The path of each signature file, one a line. The path names the recipe, which the signature does not. |
| `signatures.zst` | The JSON of those files, one after the other in the order of `signatures.txt`. They are packed together because each is nearly the same as the next. The window is 32 MB (`--long=25`), the most the reader accepts, because unpacking needs that much memory. |
| `signatures.log` | BitBake's output. It is kept out of the run's log, where it would count as part of the build. |

WiseBenchManager's web view of the runs (`souschef`) reads the first two, and its README states their form.

- **Two kinds of old files are deleted first.** BitBake never removes a signature file, and nothing in the names of two
  for one task tells the newer. `-S` also keeps a cache of the recipes, `bb_cache_SiggenRecipeInfo.dat`, whose age
  BitBake does not check.
- **It runs after the build,** because a task's unified hash is settled only once the task has run.
- **It names both targets,** because the bundle does not need all of the image's closing tasks.
