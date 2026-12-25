# meta-wisekiosk

A Raspberry Pi kiosk appliance, on the Zero W and the 3A+: WPE WebKit straight to DRM, no desktop, no display server.
The unit shows one page and is reached only over WiFi, so everything here is shaped by the fact that
a broken image needs hands on the unit to recover.

The page is **WiseKiosk** ([`WisewareOrg/WiseKiosk`](https://github.com/WisewareOrg/WiseKiosk)),
built from source into the image at one pinned commit and served by the board itself, so the panel
depends on no remote origin. Updates are RAUC A/B over U-Boot, delivered over the LAN. Site
configuration is never in the image: it is plain text files in `/boot/config` on the card, which both
slots share.

Every document in the repository is listed in [Documentation](#documentation) below.

> ## Attribution
>
> This project builds on [jsmith212/meta-autonomos](https://github.com/jsmith212/meta-autonomos),
> which supplies the `autonomos` distro, the RAUC bundle recipe and the Raspberry Pi platform layer.
> kas fetches it at a pinned commit into `sources/`; this repository contains none of it.
>
> The upstream repository carries **no top-level license**. Its core layer contains a `COPYING.MIT`
> (standard Yocto layer boilerplate) and its README defers to per-recipe licenses, so the licensing
> of the tree as a whole is unclear — all rights not clearly granted remain with its author. Nothing
> here is offered under any license on their behalf, and nothing here redistributes it — `sources/`
> is gitignored and every user fetches upstream directly from upstream.
>
> Upstream's identifiers — the `autonomos` distro, `AUTONOMOS_FEATURES`, the `meta-autonomos-*` layer
> names — are left as upstream spells them: the RAUC compatible string derives from them
> ([`docs/updates.md`](docs/updates.md) §"The one-way lock"), and the patch in
> `patches/meta-autonomos/` has to apply to upstream's files as upstream writes them.

## Mission

Give the WiseKiosk application a dedicated home on one board: one that shows it well, and that its
operator can set up and leave.

The appliance is a vessel. What the viewer sees is the application, and everything here exists
to serve that.

- **The application, shown well.** The WiseKiosk instance is on the panel, live, and running smoothly.
- **Self-sufficient.** Everything the instance needs runs on the one board. A deployment depends on
  no other machine the operator runs.
- **Isolated.** Each appliance is its own deployment, unrelated to and unconnected with every other.
- **Easy to keep.** The operator configures, deploys and maintains it, primarily without a visit to the panel.

## Architecture

```mermaid
flowchart LR
  subgraph host["Build host"]
    kas["kas + BitBake<br/>kiosk-&lt;machine&gt;.yaml"] --> wic["card image .wic"]
    kas --> raucb["update bundle .raucb"]
    raucb --> install["tools/kiosk-install.sh<br/>nginx container"]
  end
  subgraph card["SD card on the board"]
    boot["boot: FAT, shared<br/>U-Boot, kernel cmdline, config.txt"]
    a["rootfs A"]
    b["rootfs B"]
    data["/data: site config,<br/>app config, RAUC index"]
  end
  wic -- "just flash" --> card
  install -- "RAUC streams the bundle<br/>into the slot not booted" --> b
  boot -- "U-Boot picks a slot" --> a
  subgraph slot["The running slot"]
    browser["kiosk-browser<br/>WPE WebKit on DRM"] -- "http://localhost:8080" --> backend["wisekiosk backend<br/>serves the frontend and API"]
    wpa["wpa_supplicant"]
    netcheck["kiosk-netcheck"] --> good["rauc-mark-good"]
  end
  a --- slot
  data -. "read at runtime" .-> backend
  data -. "read at runtime" .-> wpa
  browser --> panel["the panel"]
```

The image is built on a host from pinned upstream layers plus this repository's one layer,
`meta-wisekiosk/`. A card is flashed once; afterwards each update is a signed RAUC bundle the board
streams into the slot it is not running, and U-Boot boots that slot next. Everything site-specific
lives on `/data`, which both slots share. On the running slot, `kiosk-browser` shows the WiseKiosk
page that the board's own backend serves, and the slot is marked good only once the board has
reached its network.

## Documentation

This is the only index of the repository's documents.

| Document | What it answers |
|---|---|
| [`.githooks/README.md`](.githooks/README.md) | The identity scan: what the public repository refuses, and the known values kept in `local/` |
| [`CLAUDE.md`](CLAUDE.md) | The rules an AI agent works under here |
| [`docs/image.md`](docs/image.md) | How the image is built: kas, layers and pins, the build host, the build stamp and the reproducibility gate |
| [`docs/display.md`](docs/display.md) | How the page reaches the panel: WPE WebKit on DRM, the launcher, the consoles |
| [`docs/updates.md`](docs/updates.md) | How a board is updated and falls back: RAUC A/B, bundles, the shared `/boot`, the signing key and its rotation |
| [`docs/device.md`](docs/device.md) | The board: configuring a card, boot, network, time, logs, memory, getting in |
| [`docs/security.md`](docs/security.md) | What the image is made of, which packages carry published vulnerabilities, and how findings are handled |
| [`docs/testing.md`](docs/testing.md) | What each testing tier proves, how the bench runner runs it, and how a test is written |
| [`docs/requirements/README.md`](docs/requirements/README.md) | What the appliance owes its viewer and operator, and which check verifies each |
| [`docs/decisions/README.md`](docs/decisions/README.md) | Which choices took a trade study, what was rejected, and why |
| [`tests/replay/README.md`](tests/replay/README.md) | What a replay set holds, and how one is re-recorded |
| [`.claude/skills/measure-first/SKILL.md`](.claude/skills/measure-first/SKILL.md) | How a question about the board is measured and tested |
| [`.claude/skills/find-board/SKILL.md`](.claude/skills/find-board/SKILL.md) | How a board's address is found when it is not known |
| [`.claude/skills/commission-board/SKILL.md`](.claude/skills/commission-board/SKILL.md) | How a new board's card is flashed and configured, and the board joined to the bench |

Each module of the layer has a README: what it puts on the image, how it fits, and its knobs.

| Module | What it is |
|---|---|
| [`classes`](meta-wisekiosk/classes/README.md) | The build stamp's cache-safety class and the static `/etc/resolv.conf` |
| [`lib/wisekiosk`](meta-wisekiosk/lib/wisekiosk/README.md) | How many compile jobs WebKit runs, from the build host's cores and memory |
| [`recipes-browser/wpewebkit`](meta-wisekiosk/recipes-browser/wpewebkit/README.md) | The engine's CVE names, for the vulnerability scan |
| [`recipes-bsp/bootfiles`](meta-wisekiosk/recipes-bsp/bootfiles/README.md) | Firmware HDMI settings in `config.txt` |
| [`recipes-bsp/u-boot`](meta-wisekiosk/recipes-bsp/u-boot/README.md) | U-Boot: no boot delay, the hardware watchdog, the start counting and the backup of the slot settings |
| [`recipes-connectivity/openssh`](meta-wisekiosk/recipes-connectivity/openssh/README.md) | One ssh host key instead of three |
| [`recipes-connectivity/wpa-supplicant`](meta-wisekiosk/recipes-connectivity/wpa-supplicant/README.md) | The WiFi unit, reading its credentials from `/data` |
| [`recipes-core/bundles`](meta-wisekiosk/recipes-core/bundles/README.md) | The adaptive update bundle and its post-install hook |
| [`recipes-core/images`](meta-wisekiosk/recipes-core/images/README.md) | The rootfs image, sized to its content |
| [`recipes-core/kiosk-bootprof`](meta-wisekiosk/recipes-core/kiosk-bootprof/README.md) | The boot profiler, and how a profile is taken and read |
| [`recipes-core/kiosk-cpufreq`](meta-wisekiosk/recipes-core/kiosk-cpufreq/README.md) | The CPU frequency cap |
| [`recipes-core/kiosk-drmgrab`](meta-wisekiosk/recipes-core/kiosk-drmgrab/README.md) | The screen reader behind screenshots |
| [`recipes-core/kiosk-hardware`](meta-wisekiosk/recipes-core/kiosk-hardware/README.md) | Boot trims, the watchdog, panic and out-of-memory settings |
| [`recipes-core/kiosk-journal`](meta-wisekiosk/recipes-core/kiosk-journal/README.md) | The persistent journal on `/data` |
| [`recipes-core/kiosk-netcheck`](meta-wisekiosk/recipes-core/kiosk-netcheck/README.md) | The network check that gates marking a slot good |
| [`recipes-core/kiosk-provision`](meta-wisekiosk/recipes-core/kiosk-provision/README.md) | Checking and applying the card's configuration at boot |
| [`recipes-core/kiosk-recover`](meta-wisekiosk/recipes-core/kiosk-recover/README.md) | The script that reverses the boot trims for debugging |
| [`recipes-core/kiosk-session`](meta-wisekiosk/recipes-core/kiosk-session/README.md) | The browser launcher and its unit |
| [`recipes-core/kiosk-soak`](meta-wisekiosk/recipes-core/kiosk-soak/README.md) | The memory and load sampler, and how to read it |
| [`recipes-core/kiosk-timesync-persist`](meta-wisekiosk/recipes-core/kiosk-timesync-persist/README.md) | The clock a boot starts at, saved across restarts and updates |
| [`recipes-core/kiosk-wifi-reload`](meta-wisekiosk/recipes-core/kiosk-wifi-reload/README.md) | The WiFi driver reload when the chip fails to start at boot |
| [`recipes-core/rauc`](meta-wisekiosk/recipes-core/rauc/README.md) | RAUC's slot table, compatible and keyring path |
| [`recipes-core/udev`](meta-wisekiosk/recipes-core/udev/README.md) | The add-on-hardware udev rules removed |
| [`recipes-devtools/nodejs`](meta-wisekiosk/recipes-devtools/nodejs/README.md) | The Node.js the app's frontend builds with |
| [`recipes-extended/zram`](meta-wisekiosk/recipes-extended/zram/README.md) | Compressed swap in RAM |
| [`recipes-kernel/linux`](meta-wisekiosk/recipes-kernel/linux/README.md) | The kernel's patches and configuration |
| [`recipes-support/icu`](meta-wisekiosk/recipes-support/icu/README.md) | The trimmed ICU locale data |
| [`recipes-wisekiosk/wisekiosk`](meta-wisekiosk/recipes-wisekiosk/wisekiosk/README.md) | The WiseKiosk application, built from source |

## Layout: scaffolding vs. layer

The repository is a project, not a layer. Exactly one directory in it is a BitBake layer.

```
meta-wisekiosk/                    <- the repository (project scaffolding)
├── README.md                      what this is; how to run the checks and change it
├── CLAUDE.md                      working rules for an AI agent
├── .claude/                       session settings, hooks and skills for an AI agent
├── kiosk-<machine>.yaml           kas config: one entry point per board
├── includes/                      repo pins and image config, pulled in by the above
│   ├── kiosk.yaml                 the image every entry point includes
│   ├── base.yaml                  every repo + commit, incl. meta-autonomos and its patches
│   ├── rauc.yaml
│   └── platforms/
│       └── raspberrypi.yaml
├── patches/<repo>/                patches kas applies to upstream checkouts
├── meta-wisekiosk/                <- THE LAYER: recipes, bbappends, classes, Python
│   ├── conf/layer.conf
│   ├── classes/
│   ├── lib/wisekiosk/             the layer's Python for bitbake
│   └── recipes-*/
├── Justfile                       build, card, board and audit commands
├── tools/                         flashing a card, bundle delivery, key
│                                  rotation, the board lock and the
│                                  reproducibility gate
├── docs/                          subsystem documents, decisions/, requirements/
├── tests/                         the bench runner's suites; tests/prechecks/ needs no board;
│                                  unit tests sit beside their units (docs/testing.md)
└── sources/                       gitignored; everything kas fetches lands here
```

New to Yocto: [`docs/image.md`](docs/image.md) explains what a layer is and what kas does with
these files.

## Quick start

Set up the build host once — Docker, the repository's Python tools (kas among them) and the shared
hash-equivalence server — as [`docs/image.md`](docs/image.md) §"Setting up a build host" says. Then:

```sh
just build                          # the image (docs/image.md)
just flash /dev/sdX                 # a new card (docs/device.md); edit its /boot/config files before first boot
just kiosk-install <board> <bundle> # an update to a running board (docs/updates.md)
uv run --locked bench exec <board> -- tools/kiosk-ssh.sh <board> 'systemctl reboot'
```

`just` alone lists every recipe beside what it does.

## Working on the repository

How a change is proposed and merged is the
[organization guide](https://github.com/WisewareOrg/.github/blob/main/CONTRIBUTING.md); the rules below
are this repository's own.

### Running the checks

```sh
just                # the recipe roster, each beside what it does
just install-hooks  # once per clone: point core.hooksPath at .githooks
```

The tools the checks run, gitleaks, shellcheck and actionlint among them, come from mise with the rest
of the toolchain ([`docs/image.md`](docs/image.md) §"Setting up a build host"). Each CI workflow
names its checks as steps, and any of them runs by hand with the command its step gives
([`docs/testing.md`](docs/testing.md) §"Running the static checks by hand"). The pre-commit hook runs
the identity scan ([`.githooks/README.md`](.githooks/README.md)) and the global gitleaks hook. None of
the static checks builds or boots anything; [`docs/testing.md`](docs/testing.md) covers the tiers that do.

### Documentation

Documentation lives beside the code it explains, and each fact is stated in the one document that owns
it and cited from everywhere else; the [index above](#documentation) says which document answers which
question. Each module of the layer has a README: what it puts on the image, how it plugs into the rest,
and the knobs that matter, in plain language. A subsystem document under `docs/` says how the modules fit
together and why, and links down to the module READMEs. A decision record in
[`docs/decisions/`](docs/decisions/README.md) holds a choice that took a trade study, with the
alternatives it rejected. No tracked document describes a particular board: what it runs, which slot
it is on, its role, or what may be done to it; that lives only in the gitignored `local/`. A rule that
holds for every board, such as how a test reaches one, is not such a description.

A section is cited as a link to the file, then `§`, then the heading in double quotes, as
[`docs/image.md`](docs/image.md) §"Building" is cited above. Lychee checks the link and its `#fragment`
offline and not the `§"Heading"` after it, so a cited heading is checked by reading. Links are
relative and resolve from the citing file's directory, a leading `/` fails, and a directory link is
never anchored: anchor its `README.md`. A new document gets a row in the index above.

### Issues

Issues block each other through GitHub's native dependency edges, never through a label.

### Justfile

- A listed recipe carries `[group()]`, then `[doc()]`, and a body that is a call to one tool or a
  short sequence of `just` and tool calls. No `if`, `case`, loop, `trap`, heredoc or `ssh` goes in the
  Justfile: that is a `tools/<recipe>.sh` the recipe calls in one line.
- The Justfile carries no comments: `[doc()]` is the documentation, and a fact a reader needs goes in
  the doc text or in the document that owns it. `help` stays ungrouped at the top of the list and
  `default` is `[private]`.
- Groups are setup, build, card, board, look, check and audit. `card` holds what writes a card; `board`
  holds whatever changes a running board; `look` holds the reads that leave it as they found it;
  `check` holds checks over the repository's own files.
- A recipe or tool runs at the committed `HEAD` of the checkout it is called from; uncommitted edits
  reach neither a build nor a board. How a recipe reaches a board, and what it holds while it does, is
  [`docs/device.md`](docs/device.md) §"Reaching a board" and [`docs/image.md`](docs/image.md) §"Building".
- The Justfile puts `.venv/bin` first on `PATH`, so a recipe runs `python3` and every tool the dev
  environment pins from the repository's venv.
- Names are kebab-case and say what the operator gets. Recipes for one board's state share the prefix
  `kiosk-`, a new wrapped tool takes the recipe's name, and existing names stand because tests and docs
  call them.

### Versions

A version is a git tag `vX.Y.Z` on `main`, `v` plus semantic versioning, with a GitHub release of the
same name. Each version has a milestone of the same name, and the version is cut when that milestone
closes, once its last issue has closed. The image and the RAUC bundle carry no version: a board names the
commit it was built from ([`docs/image.md`](docs/image.md) §"What commit an image was built from"), and
`git tag --contains <sha>` names the versions that hold it.

Closing the milestone is the cut. The [`release`](.github/workflows/release.yml) workflow runs on the
close and publishes the release, which tags `main` as it stands, under the version's name:

```sh
gh api -X PATCH 'repos/{owner}/{repo}/milestones/<number>' -f state=closed
```

It cuts nothing when the title is not `vX.Y.Z`, since that milestone is not a version, and the run says
so. It fails, red, with the reason, when a `vX.Y.Z` milestone closes with an open issue or pull request
or when the tag already exists; reopen the milestone and close it again once that is put right. The
workflow is the same as running `gh release create vX.Y.Z --target main --title vX.Y.Z --generate-notes`
by hand, which is the way to cut a version it declined. `--generate-notes` writes GitHub's "What's
Changed" list of the pull requests merged since the previous tag, or since the first commit for the first
version.
