# Updates

The board is updated over the LAN and never needs its card pulled for one. Its card holds two
complete root filesystems, slot A and slot B; it runs one, an update is written into the other, and
U-Boot boots the new slot next. If the new slot does not come up, the board falls back to the old
one by itself. Everything site-specific lives on `/data`, which both slots share, so an update
replaces the software and keeps the site.

```mermaid
flowchart LR
  host["build host<br/>just kiosk-install"] -- "bundle over HTTP" --> rauc["rauc install<br/>on the board"]
  rauc -- "writes" --> other["slot not booted"]
  rauc -- "post-install hook" --> other
  other -- "reboot: U-Boot tries it" --> boot{"boot reaches<br/>boot-complete.target?"}
  boot -- "yes: rauc-mark-good" --> good["slot marked good"]
  boot -- "no, three times, for an update on trial" --> fallback["U-Boot boots the other slot"]
```

## The card

| Partition | Holds | Written by |
|---|---|---|
| 1, FAT, `/boot` | U-Boot, its environment, `config.txt`, `cmdline.txt`, the site configuration in `config/` | the card flash; `uboot.env` by updates and the boot script; `config/` by the card's owner |
| 2, slot A | a complete rootfs | the card flash, then updates |
| 3, slot B | a complete rootfs, empty until the first update | updates |
| 4, `/data` | the app's configuration, RAUC's status and indexes, the journal, the saved clock | the card flash (empty), then the running system |

Outside the partitions, one sector at 1 MiB, in the empty space before partition 1, holds a backup of the slot
settings and the slot last started. The boot script writes it, and uses it when a power cut has spoiled
`uboot.env`; without it the defaults would start slot A whichever image was in use
([`recipes-bsp/u-boot`](../meta-wisekiosk/recipes-bsp/u-boot/README.md) §"The backup sector").

RAUC's slot table, compatible string and keyring path are in
[`recipes-core/rauc`](../meta-wisekiosk/recipes-core/rauc/README.md); the rootfs is sized to its
content and grown to its slot after each write
([`recipes-core/images`](../meta-wisekiosk/recipes-core/images/README.md)).

## Falling back

U-Boot keeps a number of tries for each slot. A new image has three, and every start uses one up until the image is
marked good. If none succeeds, the other slot starts.

Once an image is marked good, only a restart counts against it, never a power-on. A power cut during a start looks the
same as a crash, so counting power-ons would let a flickering supply move the board off an image that works. A good
image that can no longer start gives way at the sixth restart in a row without a successful start. A successful start
gives it all its tries back.

This has limits:

- **An image that is marked good and then starts fully but never reaches the network stays.** The board cannot tell it
  from a site network outage, so it does not restart, and pulling the plug does not change the image. On site, log in
  with a keyboard and run `rauc status mark-bad booted && reboot`. An update on trial that never reaches the network
  still loses a try at each start.
- **An update restored from the backup sector can stay too.** If a power cut spoiled `uboot.env` while the update was
  on trial, the backup cannot tell that from a good image, so the update gets nine tries and only restarts count. If it
  then starts but never reaches the network, it stays when the other image has no record of having reached the
  network, normally the one the card was flashed with. Otherwise `kiosk-netcheck` restarts the board at each such
  start and the update gives way. Where it stays, a keyboard is the way back, with the command above.
- **An image that crashes after it has reached the network stays**, because each start is marked good first.
- **An update on its last try can be lost to a power cut** that falls after it has reached the network and before it is
  marked good. The older image then starts.

A slot counts as booted only when
`rauc-mark-good.service` marks it good, which waits on `boot-complete.target`, and
[`kiosk-netcheck`](../meta-wisekiosk/recipes-core/kiosk-netcheck/README.md) holds that target back
until the board has reached its LAN. An update on trial that boots but cannot reach the network is therefore
treated like one that does not boot — the failure an A/B scheme does not otherwise see on a board
reached only over WiFi. An image already marked good is not: see the limits above. `kiosk-netcheck` never marks a slot bad itself, and lets a slot be marked
good when no good fallback is known.

A restart by the WiFi recovery ([`kiosk-wifi-reload`](../meta-wisekiosk/recipes-core/kiosk-wifi-reload/README.md))
is a restart, so it counts against the image: an update on trial leaves after three such boots, a good image
at the sixth restart in a row, and if the other slot fails the same way, the board restarts at every boot.

`just kiosk-rollback` marks the booted slot bad by hand, and the next reboot takes the other one. A
rollback undoes a bad rootfs only: `/data` and the boot partition are the same on both slots, so a
fault in the site configuration survives it, and is fixed by editing the card's `/boot/config` files
([`device.md`](device.md) §"Configuring a card").

A start that stops halfway is made to restart, so that it is counted. If the kernel cannot be
loaded, the boot script restarts the board. If it loads but dies before it can restart the board itself, the
hardware watchdog does. Two systemd settings in
[`kiosk-hardware`](../meta-wisekiosk/recipes-core/kiosk-hardware/README.md) cover the rest: the emergency
shell, which opens when a needed file system does not mount, lasts 5 minutes and then restarts the board, and
a start with a job that never finishes is given up after 10 minutes. A keyboard still gets the emergency
shell, but a repair typed in it is cut off at 5 minutes; typing `systemctl reboot` or pulling the plug opens
it again. The login on the second console, used when only the network is gone, has no limit.

## Delivering an update

```sh
just kiosk-install <board> <bundle>                              # install the bundle into the slot not booted
tools/kiosk-ssh.sh <board> 'systemctl reboot'                    # reboot into it
just kiosk-rollback <board>                                      # if the new slot comes up wrong
```

`just build` builds the image only; `just kiosk-bundle` builds the
signed RAUC bundle around it, for the machine `BENCH_MACHINE` names ([`image.md`](image.md)).
It leaves the bundle at `build/tmp-<machine>/deploy/images/<machine>/update-bundle-<machine>.raucb`,
the file `just kiosk-install` is given. RAUC
refuses a bundle whose image does not fit the slot. Every install, by hand, by the key rotation or
by a test, goes through [`tools/kiosk-install.py`](../tools/kiosk-install.py), whose docstring says
what it does and what it records while the slot is written.

The board streams the bundle over HTTP from a short-lived nginx on the installing host, serving that one file, and the
bundle is adaptive (`block-hash-index`): RAUC hashes both slots and fetches and writes only the
blocks neither already holds, keeping each slot's index in `/data/rauc`. RAUC documents adaptive
updates as an optimisation for HTTP streaming, and streaming is what lets it fetch by range instead
of copying the whole bundle first. The rootfs image is sized to its content rather than to its slot,
and `resize=true` in RAUC's `system.conf` grows the slot's filesystem to its partition after each
write, so an install moves and writes the image's content, not an empty filesystem the size of the
slot. The image builds no casync bundle.

What follows from that design (and from `resize=true`, as
[`recipes-core/rauc`](../meta-wisekiosk/recipes-core/rauc/README.md) says):

- A slot's first adaptive install hashes the slot to build its index, so it is the slowest.
- The installing host needs Python 3.12 or later (the standard library alone), `nginx`, and a port the
  board can reach at the address the host's ssh session comes from: `KIOSK_SERVE_PORT`, 8099 unless set,
  and in a container that port published under the same number. NAT or an ssh jump between the two breaks
  the install.
- One install per board at a time: a second install's set-up would clear the first's crash records.
  Nothing in the script stops one; the board's one Jenkins agent does for a pipeline run, and a hand
  install is the operator's to keep apart from it.

Which board these recipes reach is [`device.md`](device.md) §"Reaching a board".

## What a new slot carries

Each slot carries its own copy of the device's machine-id, which journald reads before `/data` is
mounted. The bundle's post-install hook copies it from `/data` into the slot it has just written
([`recipes-core/bundles`](../meta-wisekiosk/recipes-core/bundles/README.md)), so a board keeps one
identity, and one journal, across updates.

The same hook dates the new slot's saved clock, so its first boot starts at the install's time rather
than systemd's built-in epoch ([`recipes-core/kiosk-timesync-persist`](../meta-wisekiosk/recipes-core/kiosk-timesync-persist/README.md)).
That matters here because RAUC checks a bundle's signing certificate against the board's clock, and
refuses one that is not yet valid.

### The first boot of a written slot

The first boot of a slot an update has just written does work no later boot repeats: the units
gated on `ConditionNeedsUpdate=` (`ldconfig`, the journal catalog update, the machine-id commit)
and OpenSSH's host-key generation. Until the host keys exist `sshd` accepts no session, so for tens
of seconds the board answers `ping` and refuses `ssh`; that is not a failed update. The same work
slows everything else on that boot, so a steady-state figure is read from the second boot.

## The shared /boot

The card's first partition, FAT and mounted at `/boot`, holds U-Boot, its environment
(`uboot.env`), `config.txt` and `cmdline.txt`, and both slots share it. RAUC writes only the
rootfs slots (`RAUC_BUNDLE_SLOTS = "rootfs"`), so nothing on `/boot` travels in an update: a
`config.txt` key, the kernel command line, a device-tree overlay, U-Boot's settings and the boot script reach a
board only when its card is flashed. A card that is updated but not flashed keeps its old script, which counts every
power-on, also against an image that RAUC has marked good with nine tries. The kernel and its modules load
from the rootfs slot, so they do
travel in an update and fall back with their slot. A kernel that arrives in an update therefore runs
against the device trees, overlays and `config.txt` its card was flashed with; that is accepted
within the kernel's 6.12 series, and a move to another series needs a card flash.

A bad write to `/boot` breaks both slots at once, and the card has to be pulled. A change that can
live in the rootfs, as a unit or a sysctl, lives there, so an update carries it and a failed slot
falls back. Where a `/boot` file has to change on a running board by hand, the partition is backed
up first, each file is written atomically (temporary file, `fsync`, rename), and a restore puts back
the one file — never the whole partition, which overwrites `uboot.env` and with it both slots' boot
state.

## The one-way lock

A board accepts a bundle only when it is signed by a key in the keyring of the slot it is running,
and only when the bundle's compatible string equals its own. Neither can be undone remotely: a board
given a keyring or a compatible that no bundle matches takes no further update, and is recovered
only by flashing its card. A change to the keyring or the compatible string therefore follows the
order in "Rotating the signing key" below.

The compatible string is `autonomos-${MACHINE}`, the default of `AUTONOMOS_RAUC_COMPATIBLE` in
meta-autonomos's `autonomos-rauc.bbclass`. meta-autonomos-core's `rauc-conf.bbappend` writes it into
`/etc/rauc/system.conf` at build, so each board type refuses the other's bundles.
That is why the upstream identifiers — the `autonomos` distro, the `meta-autonomos-*` layer names — are left as
upstream spells them: moving off that class or renaming them changes the compatible and strands every
board in the field.

The layer's one `system.conf` holds the placeholder `autonomos-set-at-build` on its `compatible=` line,
which the build replaces.

## The signing key

`update-bundle.bb` signs the bundle and meta-autonomos-core's `rauc-conf.bbappend` bakes the
keyring, and both read the same `AUTONOMOS_RAUC_*` variables, set in `includes/kiosk.yaml`, so the
signer and the trusted keyring cannot drift apart. Every board type trusts the same fleet key and keyring. They name the project's key in
`local/keys/<name>/`, where `<name>` is the key the `Justfile`'s `fleet-key` names: gitignored, so it
is never committed and no clone contains it.
The build reads it from the checkout's `local/keys`.

Not committing the key is the whole protection, and the cost is that git cannot give it back:
`git clean -xfd` deletes it and no checkout restores it, so it is backed up outside the tree. Losing
every copy ends updates for every board, leaving a card flash as the only way back.

A clone without the key cannot build: recipe parsing stops on the missing `signing.cert.pem` rather
than falling back to another key and producing an image the boards reject. Before a first build the
key is restored from the backup, or, for a new fleet, made with `just rotate keygen local/keys/<name>`.
A fresh key buys no access to boards that trust another; that takes a rotation, below. A Jenkins
agent's workspace holds no key of its own: its environment names `PIPELINE_KEYS_DIR`, which
[`tools/kas-run.sh`](../tools/kas-run.sh) links at `local/keys`.

`just flash` checks the keyring baked into the image against this key and refuses a card that
differs, or one whose image and rootfs come from different builds: a card written with the wrong
keyring is repaired only by another flash.

The development key upstream ships, `development.key.pem`, is public, and no board here trusts it.
`.gitleaksignore` records the finding of the copy in this repository's git history, which the secret
scan of `wise-ci` walks; the entry goes only if that history is rewritten.

## Rotating the signing key

A board checks a bundle against the keyring of the slot it is running, not the one the bundle
carries, so a board on the old key refuses a bundle signed with the new one outright. Rotation
therefore moves the keyring in two bundles, in a fixed order:

- the **transition** bundle carries the new keyring and is signed with the old key, so a board on
  the old key accepts it; booting it makes that slot trust the new key;
- the **end-state** bundle carries the new keyring and is signed with the new key; installed from
  the slot that trusts the new key, it brings the other slot onto it.

Each phase installs to the slot not booted and reboots into it, like any update, and the other slot
keeps trusting a key it can verify, so a failed phase falls back. `tools/rotate.py run` checks after
each reboot that the board switched slots and that the booted keyring is exactly the new certificate
(its fingerprint, and one certificate), and stops with recovery guidance if either fails. Because
the keyring is one self-signed certificate, a match already means old-signed bundles are refused.

Take the board's agent offline in Jenkins before `rotate run` and bring it back afterwards: nothing else
keeps a queued job from installing over a board in mid-rotation.

1. **Make the new key** — `just rotate keygen local/keys/<name>`, named for its year (`kiosk-<year>`;
   the certificate's CN drops the prefix). `keygen` will not overwrite an existing pair, and
   `rotate build` will not rotate a key to itself.
2. **Build the two bundles** — `just rotate build local/keys/<name>` writes `transition.raucb` and
   `new-signed.raucb` under the gitignored `build/rotation/`, and checks with `debugfs` that the
   keyring baked into the rootfs is the new certificate; it fails when `debugfs` or the rootfs is
   missing. A build whose keyring is not shown to be the new certificate leaves its bundles in
   `build/rotation/unverified/`, where `rotate run` does not look. This step takes two full builds.
3. **Rotate one board and prove it** — `just rotate run <board> local/keys/<name>`. The board
   and the new key directory are both required, so no default can choose the board.
4. **Rotate every other board** the same way, once per board type: `rotate build` builds the bundles
   for the machine `BENCH_MACHINE` names, so a second board type takes its own pass. Flashing a card with the new keyring is the fallback,
   never a step ahead of the first board's proof.

Once every board is rotated, four sites that name the key by hand change together —
earlier, and the build signs with a key the boards do not trust:

| Site | What to change |
|---|---|
| `Justfile` — `fleet-key` | The key name: the `flash` keyring check and the `rotate` recipe's old-key default. |
| `includes/kiosk.yaml` — `AUTONOMOS_RAUC_KEY_DIR` | The same name; BitBake cannot read a `just` variable. |
| [`image.md`](image.md) — the `keygen` command of §"The build environment" | The same name. |
| `.github/workflows/build-env.yml` — the `keygen` step | The same name. |

`build/rotation/keydir` is scratch: `rotate build` copies both keys there, mode `700` and `600`, so
the rotation build can sign with the old key while baking the new keyring. The tool is
[`tools/rotate.py`](../tools/rotate.py), wrapped by the `rotate` recipe in [`Justfile`](../Justfile).
