---
name: commission-board
description: >-
  Commission a new wisekiosk board onto the bench: flash and configure its card from a Windows host
  running the tree in WSL, find it on the LAN, register it as a labgrid place, and run the bench suite
  on it. Invoke when a new board or a new card joins the bench, when a card is re-flashed, or when a
  card's site configuration has to be written or fixed.
---

# Commission a board

The steps a new board takes from a blank card to a bench run. The owner's only part is moving the card
and plugging the board in. No step names a board, an address or a bus id in a tracked file: those go in
the gitignored `local/` ([`CONTRIBUTING.md`](../../../CONTRIBUTING.md)).

## 1. Flash the card

[`docs/device.md`](../../../docs/device.md) §"Configuring a card" owns what `just flash` checks and
writes. On a host that runs the tree in WSL, the card reader is a Windows USB device. WSL sees it only
while it is attached with [usbipd-win](https://github.com/dorssel/usbipd-win), so the reader goes to WSL
for the flash and back to Windows for the configuration:

```sh
usbipd.exe list                          # the reader is the "USB Mass Storage Device" row; note its BUSID
usbipd.exe attach --wsl --busid <busid>  # needs the row to be Shared (a one-time `usbipd bind`, as admin)
lsblk -o NAME,SIZE,TRAN,RM,LABEL         # the card is the usb disk with RM=1
BENCH_MACHINE=<machine> just flash /dev/sdX
```

`<machine>` is the board's Yocto machine (`raspberrypi0-wifi`, `raspberrypi3-64`). `just flash`
asks before writing and makes one `sudo` call. That call is the only privileged step. With
`SUDO_ASKPASS` set, it is a prompt on the desktop, so someone has to be there to answer it. The write
and read-back of a full card take about 15 minutes through a USB 2 reader.

## 2. Configure the card — no `sudo`

The four files in `/boot/config` on the FAT boot partition are plain text and need no privilege. Do not
mount the card in WSL: WSL auto-mounts nothing, so a mount there needs `sudo`. Hand the reader back to
Windows instead. Windows mounts the boot partition (label `boot`) as a drive letter:

```sh
usbipd.exe detach --busid <busid>
powershell.exe -NoProfile -Command "Get-Volume | Where-Object DriveType -eq 'Removable'"
```

Write the four files through that drive with `Copy-Item` from a WSL path (`wslpath -w <dir>`), which
copies bytes and keeps LF line endings. Then compare `Get-FileHash` with `sha256sum`.
- `wpa_supplicant.conf`: the site's network. The simplest source is a running board's own file, read
  under a hold, written to a file and never printed:
  `uv run --locked bench exec <place> -- tools/kiosk-ssh.sh <place> 'cat /boot/config/wpa_supplicant.conf' > <file>`.
- `hostname`: a name no other board on the LAN uses.
- `resolv.conf`: `nameserver <the router>`.
- `kiosk.conf`: as the other bench boards have it.

Eject the drive before pulling the card:
`(New-Object -comObject Shell.Application).Namespace(17).ParseName('<X>:').InvokeVerb('Eject')`.

## 3. Find the board

WSL's NAT network does not see the LAN's neighbour table, so look from Windows. Ping every address of
the `/24`, then list the neighbours whose MAC has a Raspberry Pi vendor prefix (the list is in
[find-board](../find-board/SKILL.md)). The new board is the one that was not there before power-on.
find-board's step 3 then confirms it.

## 4. Register it with the bench

[WiseBenchManager's README](https://github.com/WisewareOrg/WiseBenchManager/blob/main/README.md),
"More than one board", owns the place, the exporter and the env file. In short:

```sh
uv run --locked labgrid-client -p <place> create
uv run --locked labgrid-client -p <place> set-tags machine=<machine>   # not ci=yes until it has passed
uv run --locked labgrid-client -p <place> add-match '<exporter-host>/<place>/NetworkService'
```

- **Address.** Add `<place>: NetworkService: {address, username: root}` to the exporter's config, then
  restart the exporter unit.
- **Env file.** Write `<state>/boards/<place>/env.yaml`: a target `main` with a `RemotePlace` naming
  the place and an `SSHDriver`.
- **Power plug.** Add an `ExternalPowerDriver` only if the board has a switched plug. Without one,
  the power-cut cases skip on that board ([`docs/testing.md`](../../../docs/testing.md)).

## 5. Run the bench suite

```sh
uv run --locked bench exec <place> -- tools/kiosk-ssh.sh <place> 'cat /proc/device-tree/model'
bench test --board <place> <ref>
```

The first command confirms the board is the expected one. The second is the bench run
([`docs/testing.md`](../../../docs/testing.md) §"Running it").
