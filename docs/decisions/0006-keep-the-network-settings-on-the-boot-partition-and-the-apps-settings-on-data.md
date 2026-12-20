# 0006 — Keep the network settings on the boot partition and the app's settings on /data

**Status:** accepted
**Decided:** 2026-12-19 (#549 operator settings: network settings any computer can edit, and a record of where each setting lives)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-19 — first written (#549 operator settings: network settings any computer can edit, and a record of where each setting lives).

## Context

An operator with minimal technical literacy must be able to inspect and change the appliance's network
settings from any computer, with no extra software, and the settings must survive a power cut. The
appliance holds two kinds of setting:

- **The network settings**, four site files on the card: `wpa_supplicant.conf`, `hostname`,
  `resolv.conf` and `kiosk.conf`. They are edited by plugging the card into a computer.
- **The app's settings**, `config.json`, which the app reads and writes itself.

Where each lives decides who can edit it, what a power cut can damage, and what the board must do at
boot to read it. The choice was weighed against four criteria:

1. **Any computer can edit it.** Windows, macOS and Linux, with no extra software.
2. **Nothing on the board writes it**, or, where something does, a power cut cannot damage it.
3. **No card layout change and no card flash.**
4. **Any Windows editor is safe.** A CRLF line ending or a UTF-8 byte-order mark (BOM) must not break
   the board.

## Decision

### D1 — The network settings stay in `/boot/config` on partition 1, FAT

The four site files stay where they are. Every Windows, macOS and Linux computer reads and writes FAT
with no extra software, so the operator edits them by plugging in the card.

### D2 — The app's settings stay in `/data/config/config.json` (ext4), and change through the app

The app reads and writes the file directly. Its editor is how an operator changes these settings; the
card is not.

### D3 — The Wi-Fi file stays in `wpa_supplicant.conf` format, opening with a comment that names the two lines to change

The comment names the network's name and password lines and tells the operator to keep the quotes and
save as plain text.

### D4 — Nothing on the board writes the network settings

`update_config=1` is deleted from the template, so wpa_supplicant cannot rewrite its file, and no other
component writes `/boot/config`.

### D5 — The board reads cleaned copies of the network files, made in `/run/kiosk` at boot; the card's files are never rewritten

At boot, `kiosk-provision` uses the image's own busybox `sed` to copy each of the four files into
tmpfs, stripping a leading UTF-8 BOM and the CR of each CRLF. Every reader then reads the copy, so any
Windows editor is safe. When `sed` fails on a file, no copy is left and the journal says so; there is no
verbatim fallback, because `sed` fails only on an I/O error, never on text an editor wrote, so a fallback
could only turn a broken card into a silent degradation.

## Alternatives considered

### D1 — The network settings stay in `/boot/config` on partition 1, FAT

- **A separate FAT configuration partition.** The card has four primary partitions, all in use, so this
  means an extended partition and a flash of every card. Whether Windows mounts a logical partition on
  the owner's reader is unmeasured. It is overbuild for files nothing on the board writes (D4).
- **Moving the network settings to ext4 and editing them through WSL.** It needs WSL, administrator
  rights and a terminal, which are beyond the operator.

### D2 — The app's settings stay in `/data/config/config.json` (ext4), and change through the app

- **A second partition for the app's config.** FAT has no per-file permissions, so the app's user would
  either reach the Wi-Fi passphrase or need a volume of its own. A read-write FAT mount writes its boot
  sector when it mounts (`fs/fat/inode.c` `fat_set_state`), so after every power-off the volume is left
  marked dirty and Windows offers to scan it.
- **An inbox on the boot partition, imported into `/data` at boot.** A boot-time write, two copies of one
  value, and JSON for the operator to edit, which this operator cannot do.
- **Editing `config.json` on ext4 through WSL.** It needs WSL, administrator rights and a terminal, which
  are beyond the operator; the app's editor is how an operator changes these settings.

### D3 — The Wi-Fi file stays in `wpa_supplicant.conf` format, opening with a comment that names the two lines to change

- **A plain `wifi.txt` converted at boot.** It is a second format, and the converter would be a writer at
  boot.

### D4 — Nothing on the board writes the network settings

- **Keep `update_config=1`.** It is a latent writer to a file the operator owns, with no caller.
- **A board-side safe-write command** (temp file, fsync, rename) for the settings. It would serve no
  writer, because none exists.

### D5 — The board reads cleaned copies of the network files, made in `/run/kiosk` at boot; the card's files are never rewritten

- **Rewriting the files in place on `/boot`.** It is a write to the boot partition on every boot, which
  contradicts D4. It would break if `/boot` became read-only, and a power cut during the rewrite could
  damage the operator's file.
- **Relying on each reader's parser.** Measured from source:
  - wpa_supplicant 2.10 skips `\r` (`src/utils/config.c` `wpa_config_get_line`) but treats a BOM line as
    invalid, and then fails to load;
  - systemd 255's env-file parser treats `\r` as a newline but does not strip a BOM;
  - glibc 2.39's resolver ends the `nameserver` address at `" \t\n"`, so `1.2.3.4\r` fails
    `__inet_aton_exact` and the board has no DNS (`resolv/res_init.c`);
  - `kiosk-provision`'s hostname read drops `\r` but keeps a BOM.
- **An `ExecStartPre=` cleaner in each reader's unit.** Two of the four files (`resolv.conf`, `hostname`)
  have no reader unit, so the list would be split across three places.
- **The `dos2unix` package.** It is a new image package, and for its unit test to run the real tool it
  needs a host pin, a Renovate rule and a version-parity check against the image. The busybox `sed` the
  image already ships does the same two edits.
- **busybox's own `dos2unix` applet.** poky's defconfig leaves it off, and it keeps a BOM in any case.
- **Telling the operator which editor or encoding to use.** Criterion 4 is that any Windows editor is
  safe.
- **A verbatim copy when `sed` fails.** Rejected as stated in D5.

## Consequences

- **The power-cut need is met by construction.** The network settings have no writer on the board (D4),
  and the board's step writes only tmpfs (D5). The app's settings are on journaled ext4 (D2), and
  TST021<!-- Configuration held across a power cut --> shows `config.json` held across a power cut.
- **An edit over ssh applies at the next boot**, or after restarting `kiosk-provision` and then the
  reader. The card workflow (edit on a PC, put the card back, power on) is unchanged.
- **Saving the app's file safely is the editor's concern.** The app's editor owns the write path for
  `config.json`; this decision does not provide one.
- **`uboot.env`'s writes to partition 1 (#329 No write to the card leaves the board unable to start) and the time zone's home
  (#328 Timezone set over the air survives an image update) are separate decisions.**
- **No layout change and no card flash.** Every existing card keeps working.
