---
name: commission-board
description: >-
  Commission a new wisekiosk board onto the bench: flash and configure its card from a Windows host
  running the tree in WSL, find it on the LAN, register it as a labgrid place, and run the bench suite
  on it. Invoke when a new board or a new card joins the bench, when a card is re-flashed, or when a
  card's site configuration has to be written or fixed.
---

# Commission a board

The steps a new board takes from a blank card to a bench run. The owner's parts are:

- a one-time `usbipd bind` of the card reader, as a Windows administrator;
- answering the one `sudo` prompt of the flash;
- moving the card into the board and powering it.

No step names a board, an address or a bus id in a tracked file. Those go in the gitignored `local/`
(the [organization guide](https://github.com/WisewareOrg/.github/blob/main/CONTRIBUTING.md#public-repositories)'s public-repository rule).

## 1. Flash the card

[`docs/device.md`](../../../docs/device.md) §"Configuring a card" owns what `just flash` checks and
writes. On a host that runs the tree in WSL, the card reader is a Windows USB device. WSL sees it only
while it is attached with [usbipd-win](https://github.com/dorssel/usbipd-win), so the reader goes to WSL
for the flash and back to Windows for the configuration:

```sh
usbipd.exe list                          # the reader is the "USB Mass Storage Device" row; note its BUSID
usbipd.exe attach --wsl --busid <busid>  # needs the row to be Shared: the owner's one-time `usbipd bind`
lsblk -o NAME,SIZE,TRAN,RM,LABEL         # the card is the usb disk with RM=1
BENCH_MACHINE=<machine> just flash /dev/sdX
```

`<machine>` is the board's Yocto machine; [`docs/image.md`](../../../docs/image.md) lists them.

`just flash` builds the image first, under the bench's build hold:

- a machine already built at this commit takes minutes;
- a machine's first, cold build takes hours.

Then it asks before writing, and makes one `sudo` call. With `SUDO_ASKPASS` set, that call is a prompt
on the desktop, which the owner answers. Tell them when the build is done, not before. Writing and
reading back a full card takes about 15 minutes through a USB 2 reader.

## 2. Configure the card, with no `sudo`

The four files in `/boot/config` on the FAT boot partition are plain text and need no privilege. Do not
mount the card in WSL: WSL auto-mounts nothing, so a mount there needs `sudo`. Hand the reader back to
Windows instead. Windows mounts the boot partition (label `boot`) as a drive letter:

```sh
usbipd.exe detach --busid <busid>
powershell.exe -NoProfile -Command "Get-Volume | Where-Object DriveType -eq 'Removable'"
```

Prepare the four files in the session's scratchpad, never in the checkout, which is a public
repository:

- **`wpa_supplicant.conf`** — the site's network. The simplest source is a running board's own file.
  Read it under a hold, redirect it into the scratchpad and never print it:
  `uv run --locked bench exec <place> -- tools/kiosk-ssh.sh <place> 'cat /boot/config/wpa_supplicant.conf' > <scratchpad>/wpa_supplicant.conf`.
- **`hostname`** — a name no other board on the LAN uses.
- **`resolv.conf`** — `nameserver <the router>`.
- **`kiosk.conf`** — as the other bench boards have it.

Copy the files to `<X>:\config\` with PowerShell's `Copy-Item`, from the scratchpad's Windows path
(`wslpath -w <dir>`). `Copy-Item` copies bytes, so the files keep LF line endings. Compare `Get-FileHash`
with `sha256sum`, then delete the scratchpad's copy of `wpa_supplicant.conf`.

Eject the drive before pulling the card:
`(New-Object -comObject Shell.Application).Namespace(17).ParseName('<X>:').InvokeVerb('Eject')`.

## 3. Find the board

First read the router, as [find-board](../find-board/SKILL.md) steps 1 and 2 say. A board can answer
on the LAN without appearing in the router's attached-device view. When the router does not list it,
look from Windows. WSL's NAT network does not see the LAN's
neighbour table. Ping every address of the `/24` from PowerShell, then list the neighbours whose MAC
starts with a vendor prefix from find-board:

```powershell
1..254 | % { [void](New-Object Net.NetworkInformation.Ping).SendPingAsync("<subnet>.$_", 500) }; sleep 3
Get-NetNeighbor -AddressFamily IPv4 | ? { $_.LinkLayerAddress -match '^(B8-27-EB|DC-A6-32|E4-5F-01|28-CD-C1|2C-CF-67)' }
```

Run it once before power-on and once after. The new board is the address that was not there before.
Confirm it in step 4: until the board is registered, the bench cannot reach it.

## 4. Register it with the bench, then confirm

[WiseBenchManager's README](https://github.com/WisewareOrg/WiseBenchManager/blob/main/README.md),
"More than one board", owns the place, the exporter config and the env file. A new board takes all
three. Give the env file an `ExternalPowerDriver` only when the board has a switched plug; without
one, the cases that need it are skipped on that board ([`docs/testing.md`](../../../docs/testing.md)).

Restart the exporter unit after adding the address, once no place is held. Then confirm the board,
which is find-board's step 3:

```sh
uv run --locked bench exec <place> -- tools/kiosk-ssh.sh <place> 'cat /proc/device-tree/model'
```

The board is the expected one when this prints its model.

Give the board the same `/data/config/config.json` as the other bench boards. A board that still
holds the image's seeded config makes the config-held checks report INVALID, because a loss of the
config could not show. Copy the file from a board that has it, through the scratchpad:

```sh
uv run --locked bench exec <from> -- tools/kiosk-ssh.sh <from> 'cat /data/config/config.json' > <scratchpad>/config.json
uv run --locked bench exec <place> -- bash -c "tools/kiosk-ssh.sh <place> 'cat > /data/config/config.json && systemctl restart wisekiosk' < <scratchpad>/config.json"
```

## 5. Run the bench suite

```sh
bench test --board <place> <ref>
```

[`docs/testing.md`](../../../docs/testing.md) §"Running it" covers what this runs. `bench test` returns
once the job has started. The run's progress is in the board's
`records/<timestamp>/bench.log` under the bench's state folder.
