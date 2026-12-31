# The device

A Raspberry Pi Zero W driving one panel: one ARMv6 core (BCM2835) at up to 1 GHz, 512 MB
of RAM, WiFi on a BCM43430 over SDIO, HDMI to the panel, no battery-backed clock, and no serial
console. Everything the board runs, and the order it boots in, is shaped by three facts: it is
reached only over WiFi, a broken image needs hands on the unit to recover, and its one core is busy
through the whole of boot.

## Configuring a card

The image carries no site configuration. A card's per-board configuration is four plain text files in
`/boot/config` on its FAT boot partition: `wpa_supplicant.conf` (the WiFi SSID and passphrase, each in
plain quotes), `hostname`, `resolv.conf` and `kiosk.conf`. `just flash` writes them as templates that
hold `CHANGE_ME` where a site value goes, so a card is configured, or a wrong WiFi password fixed, by
plugging it into any machine and editing a text file: no wipe, no reflash, no `sudo`. Every site value
lives outside this repository, on the card, and none becomes something bitbake reads: that would make
one image per site, with that site's wireless credentials inside every update bundle.

```sh
just flash <commit> /dev/sdX         # the full commit hash, and the whole card, not a partition
just flash-clean <commit> /dev/sdX   # the same, for a used kiosk card that goes to someone else
```

Which one depends on the card, because `just flash` leaves the old data wherever the image is empty:

| The card | Write it with |
|---|---|
| New, or your own board's | `just flash`: the fast one |
| A used kiosk card that goes to someone else | `just flash-clean`: overwrites everything the kiosk stored on the card |
| A used card that held anything but a kiosk | Overwrite the whole card with another tool first, then `just flash`: neither recipe reaches past the image's end |

The image covers all of a kiosk's partitions because `/data` keeps the size it was built with; meta-autonomos's
`grow-data` feature, which this layer leaves off, would let it outgrow the image. Overwriting does not reach blocks the
card's own controller has retired.

Both write the card image Jenkins built from that commit, for the board type `BENCH_MACHINE` names
([`image.md`](image.md) lists them). They ask Jenkins for the build, and stop with nothing written when there is none.
Which images Jenkins offers is [`testing.md`](testing.md) §"Running it". Where Jenkins is, and a login that can read there, come from the environment
or the untracked `.env`:

```sh
JENKINS_FOLDER_URL=https://jenkins.example.com/job/<folder>   # the folder that holds this repository's jobs
JENKINS_LOGIN='<user>:<password or API token>'
```

[`bmaptool`](https://github.com/yoctoproject/bmaptool) does the writing, as root through `sudo`. It refuses a device that
is in use, and one whose sysfs `removable` is not 1, so a built-in card slot that reports 0 cannot be written; use a USB
card reader.

`just flash` writes only the blocks in the image's block map, and checks them against its checksums as it writes.
`just flash-clean` does without the map, so nothing checks those checksums; it runs `bzip2 --test` on the image before it
writes, which finds a damaged or incomplete file. Neither reads the card back.

Both then clear the gap before the first partition, which holds the boot script's backup sector: its old settings would
otherwise choose the new card's first slot ([`recipes-bsp/u-boot`](../meta-wisekiosk/recipes-bsp/u-boot/README.md)
§"The backup sector").

Without Jenkins, write the `.wic.bz2` your own build leaves in `build/tmp-<machine>/deploy/images/<machine>/` with any tool that writes a whole
card image.

At boot, [`kiosk-provision`](../meta-wisekiosk/recipes-core/kiosk-provision/README.md) logs which of the
files are missing, makes cleaned copies of the four files in `/run/kiosk`, applies the hostname from the copy, keeps the machine-id on `/data`, and
seeds the app's configuration, `/data/config/config.json`, from the image's example when there is none.
Once seeded the operator owns that file, and no update overwrites it. `wpa_supplicant`, the browser
and the resolver read those copies, never the card's files, so any Windows editor is safe and nothing on
the board writes `/boot/config`; a change made over ssh applies after a reboot (the
[`kiosk-provision`](../meta-wisekiosk/recipes-core/kiosk-provision/README.md) README has the rule). A card whose files were never edited has no
network. `/boot` is mounted for root only. An update writes the root filesystem slots and `uboot.env`,
never the boot partition's files, so `/boot/config` survives updates. A board whose running image
predates `/boot/config` has its files in `/data/config`; it copies the four of them to `/boot/config` over
ssh (`tools/kiosk-ssh.sh <board>`, `mkdir -p /boot/config && cp /data/config/wpa_supplicant.conf
/data/config/hostname /data/config/resolv.conf /data/config/kiosk.conf /boot/config/`) before it takes
the first update that reads them.

`KIOSK_URL` is optional: the template's `kiosk.conf` is a comment, and the card's owner sets
`KIOSK_URL` there to another origin, which stays supported for debugging; without it the browser shows the
board's own app ([`display.md`](display.md) §"The launcher").

The machine-id is 32 lowercase hex characters and unique to each board: systemd derives the
network's DHCP identifier from it, so two boards sharing one collide on the LAN. `kiosk-provision` copies
the board's own to `/data/etc/machine-id` when `/data` has none, and each update copies it into the
slot it writes ([`updates.md`](updates.md) §"What a new slot carries").

Losing `/data` costs the app's configuration and the saved state, not the site configuration, which is
on the boot partition.

## Boot

U-Boot boots with no delay ([`recipes-bsp/u-boot`](../meta-wisekiosk/recipes-bsp/u-boot/README.md)),
loads the kernel from the slot it picked, and systemd brings up the rest. The core is saturated from
the kernel's start to the page, so the image carries as little as it can ahead of the network:
[`kiosk-hardware`](../meta-wisekiosk/recipes-core/kiosk-hardware/README.md) masks the units and udev
rules a kiosk with no login session, no resolver daemon and no add-on hardware does not need,
[`recipes-core/udev`](../meta-wisekiosk/recipes-core/udev/README.md) removes the add-on-hardware rule
file, and
[`classes`](../meta-wisekiosk/classes/README.md) replaces the resolver daemon with a static
`/etc/resolv.conf` pointing at the copy of the card's `/boot/config/resolv.conf` that `kiosk-provision` makes in `/run` at boot. `includes/kiosk.yaml` removes from the image what
this board has no use for — Bluetooth, audio, touchscreen, the serial console, the syslog daemons
journald already covers, the hardware database, every locale but one and every time zone but the
Americas — and keeps keyboard and USB host support for the recovery console.

[`kiosk-bootprof`](../meta-wisekiosk/recipes-core/kiosk-bootprof/README.md) measures a boot, for
one boot at a time; it is part of the image and inert until armed.

## Network

`wpa_supplicant` joins the site's network with the credentials in `/boot/config/wpa_supplicant.conf`
([`recipes-connectivity/wpa-supplicant`](../meta-wisekiosk/recipes-connectivity/wpa-supplicant/README.md)).
A board without a network is a board nobody can reach, so the unit waits for the WiFi interface to
exist and restarts on failure. [`kiosk-netcheck`](../meta-wisekiosk/recipes-core/kiosk-netcheck/README.md)
withholds marking a slot good until the board has reached its LAN, which is how a slot that boots but
cannot reach the network falls back ([`updates.md`](updates.md) §"Falling back"). When the WiFi chip
fails to start at boot, the board reloads the WiFi driver, and restarts if that fails
([`kiosk-wifi-reload`](../meta-wisekiosk/recipes-core/kiosk-wifi-reload/README.md)).

## Time

The board has no clock that survives power-off. Each boot starts at the time the appliance last
saved, and `systemd-timesyncd` corrects it from NTP once the network is up
([`kiosk-timesync-persist`](../meta-wisekiosk/recipes-core/kiosk-timesync-persist/README.md)). The time zone is set in the image by
`DEFAULT_TIMEZONE`, because a setting made on the board would not survive an update.

## Logs and crash records

The journal is the board's only evidence channel, and it lives on `/data`
([`kiosk-journal`](../meta-wisekiosk/recipes-core/kiosk-journal/README.md)), so the logs of a slot
that failed survive the fallback that replaces it. A reset or a panic leaves its own record in
pstore, a region of RAM that survives a reset: the kernel's console tail through the `ramoops`
overlay, and its soft-lockup detector's panic record through the kernel's config fragments
([`recipes-kernel/linux`](../meta-wisekiosk/recipes-kernel/linux/README.md)). The overlay is a
`config.txt` line, so a board gains it only when its card is flashed ([`updates.md`](updates.md)
§"The shared /boot").

A panic restarts the board. Before userspace is up only the kernel command line can arrange that,
so `panic=10` is there (on `/boot`, so set when the card is flashed: [`updates.md`](updates.md)
§"The shared /boot"); once userspace is up,
`kiosk-hardware`'s sysctls panic on any oops and reboot a second later, and systemd pets the hardware
watchdog, which resets a board whose PID 1 stops answering. U-Boot starts the same hardware watchdog
before it hands over, so a kernel that dies before it can panic is restarted too
([`recipes-bsp/u-boot`](../meta-wisekiosk/recipes-bsp/u-boot/README.md) §"How it fits").

## Memory

A board whose memory runs out thrashes rather than kills: code pages refault from the card and
compressed pages fill zram, so the kernel's OOM killer never runs, PID 1 starves and the watchdog
resets the board with no message. Ending that needs something inside the kernel, because whatever
starves PID 1 starves a userspace watcher too; something that sees file-page thrash, not only low
free memory; something that acts inside the hardware watchdog's window
([`kiosk-hardware`](../meta-wisekiosk/recipes-core/kiosk-hardware/README.md)); and something an update can
deliver, without a WebKit rebuild or a write to the shared `/boot`.

`kiosk-hardware` writes `1000` to MGLRU's `min_ttl_ms`, the value the kernel's documentation names.
`kswapd`, a kernel thread starvation cannot stop, compares the age of the oldest file-page
generation with it; a younger generation means the working set is evicted faster than the limit
allows, and the kernel calls the OOM killer (`Documentation/admin-guide/mm/multigen_lru.rst`,
"Thrashing prevention"). The thrash then ends in a kill the kernel logs, which reaches the journal
and, across a reset, pstore. The browser and the backend restart on any exit, so the panel comes
back as it does after the browser is killed; a process holding memory it cannot give back is killed
repeatedly instead of the board resetting. Swap is a compressed RAM device of half the board's
memory ([`recipes-extended/zram`](../meta-wisekiosk/recipes-extended/zram/README.md)).

[`kiosk-soak`](../meta-wisekiosk/recipes-core/kiosk-soak/README.md) samples the browser's and the
system's memory, load and temperature into `/data` on a timer, and its README says how to read a
long run.

## CPU frequency

At its top operating point (1000 MHz) under sustained WiFi and network load, the Zero W corrupts
memory: the oopses land in the network receive path and pstore keeps them. Every lower operating
point holds, so [`kiosk-cpufreq`](../meta-wisekiosk/recipes-core/kiosk-cpufreq/README.md) caps the
core below it, at a tenth of peak CPU.

## Reaching a board

Every recipe that talks to a board takes the board's name as its first argument, and is refused without
one, except `just kiosk-diagnose`: it reaches the board a labgrid env file describes, through labgrid
([`testing.md`](testing.md) §"Running it"). The name is the one `ssh` connects to as `root`, and
it is kept in the gitignored `local/`, since no address is in the tree. It comes after the
subcommand for `rotate`, and has no default because a default would let the environment pick
the board for a keyring change. These recipes reach the board through
[`tools/kiosk-ssh.sh`](../tools/kiosk-ssh.sh). It does not check the board's
host key, because each slot generates its own and a board's key changes with its image. The
[find-board](../.claude/skills/find-board/SKILL.md) skill learns a board's address on the LAN.

## Getting in

Root logs in over ssh with no password, against the one host key the image's sshd generates
([`recipes-connectivity/openssh`](../meta-wisekiosk/recipes-connectivity/openssh/README.md)): the
image carries `debug-tweaks`, because a board nobody can
log into is recovered only by pulling its card. That is a known gap, tracked as #7 debug-tweaks
empty root password.

With the network gone, a USB keyboard reaches a login on `tty2` ([`display.md`](display.md)
§"Consoles").

For a debugging session, [`kiosk-recover`](../meta-wisekiosk/recipes-core/kiosk-recover/README.md)
undoes `kiosk-hardware`'s boot trims and reboots. The image ships it as `/usr/sbin/kiosk-recover`:

```sh
kiosk-recover --dry-run   # list exactly what would change; touch nothing
kiosk-recover             # apply and reboot
```

A slot that gives no shell is an A/B fallback ([`updates.md`](updates.md) §"Falling back").
