---
name: commission-board
description: >-
  Commission a new wisekiosk board for testing: flash and configure its card from a Windows host
  running the tree in WSL, find it on the LAN, give it a Jenkins agent, and run the target suite
  on it. Invoke when a new board or a new card joins the test boards, when a card is re-flashed, or when a
  card's site configuration has to be written or fixed.
---

# Commission a board

The steps a new board takes from a blank card to a pipeline run. The owner's parts are:

- a one-time `usbipd bind` of the card reader, as a Windows administrator;
- answering the `sudo` prompt of the flash;
- moving the card into the board and powering it.

No step names a board, an address or a bus id in a tracked file. Those go in the gitignored `local/`
(the [organization guide](https://github.com/WisewareOrg/.github/blob/main/CONTRIBUTING.md#public-repositories)'s public-repository rule).

## 1. Flash the card

[`docs/device.md`](../../../docs/device.md) §"Configuring a card" owns what `just flash` checks and
writes, which card needs `just flash-clean` or a full overwrite instead, and the Jenkins settings
it needs. On a host that runs the tree in WSL, the card reader is a
Windows USB device. WSL sees it only while it is attached with
[usbipd-win](https://github.com/dorssel/usbipd-win), so the reader goes to WSL for the flash and back to
Windows for the configuration:

```sh
usbipd.exe list                          # the reader is the "USB Mass Storage Device" row; note its BUSID
usbipd.exe attach --wsl --busid <busid>  # needs the row to be Shared: the owner's one-time `usbipd bind`
lsblk -o NAME,SIZE,TRAN,RM,LABEL         # the card is the usb disk with RM=1
BENCH_MACHINE=<machine> just flash <commit> /dev/sdX
```

`<machine>` is the board's Yocto machine; [`docs/image.md`](../../../docs/image.md) lists them.

`<commit>` is the full hash of a commit Jenkins has built for that machine. When it has none, start the pipeline on that
commit first ([`docs/testing.md`](../../../docs/testing.md) §"Running it").

`just flash` does not ask before writing. Once the image is fetched it prints the device with its size and model, and
then `sudo` prompts, on the desktop where `SUDO_ASKPASS` is set. The prompt names no device: tell the owner which device
you will pass before you run it. Another prompt can follow the write, if the first authorization has expired.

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
  Redirect it into the scratchpad and never print it:
  `tools/kiosk-ssh.sh <board> 'cat /boot/config/wpa_supplicant.conf' > <scratchpad>/wpa_supplicant.conf`.
- **`hostname`** — a name no other board on the LAN uses.
- **`resolv.conf`** — `nameserver <the router>`.
- **`kiosk.conf`** — as the other test boards have it.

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
Confirm it in step 4.

## 4. Give it a Jenkins agent, then confirm

A board is tested by a Jenkins agent labelled `board-<machine>`, which holds the board's labgrid `env.yaml` at
`/board/env.yaml` ([`docs/testing.md`](../../../docs/testing.md) §"Running it"). The env file names a target
`main` with a `NetworkService` resource carrying the board's address and an `SSHDriver`. It gets an
`ExternalPowerDriver` only when the board has a switched plug; without one, the cases that need it are skipped
on that board. Neither the address nor the env file goes in a tracked file. The site's Jenkins
configuration, which is not in this repository, creates the agent and gives it the label.

Then confirm the board, which is find-board's step 3:

```sh
tools/kiosk-ssh.sh <board> 'cat /proc/device-tree/model'
```

The board is the expected one when this prints its model.

Give the board the same `/data/config/config.json` as the other test boards. A board that still
holds the image's seeded config makes the config-held checks report INVALID, because a loss of the
config could not show. Copy the file from a board that has it, through the scratchpad:

```sh
tools/kiosk-ssh.sh <from> 'cat /data/config/config.json' > <scratchpad>/config.json
tools/kiosk-ssh.sh <board> 'cat > /data/config/config.json && systemctl restart wisekiosk' < <scratchpad>/config.json
```

## 5. Run the target suite

Start the Jenkins pipeline with `BENCH_MACHINE` set to the board's machine and `BUILD` off, so the suite tests
the board as the card was flashed ([`docs/testing.md`](../../../docs/testing.md) §"Running it" covers the
parameters and what the suite runs). The run's result is its `records/suite.xml` in the Jenkins build.
