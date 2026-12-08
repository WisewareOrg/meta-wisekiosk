# bootfiles

`rpi-config_%.bbappend` appends three firmware HDMI settings to the `config.txt` that meta-raspberrypi
deploys: `hdmi_force_hotplug=1`, `hdmi_group=1` and `hdmi_mode=16` (CEA 1080p60). Forced hotplug brings
the output up when the display is off or slow to answer at boot.

The same bbappend deploys the four per-board config templates (`files/kiosk-config/`: `wpa_supplicant.conf`,
`hostname`, `resolv.conf`, `kiosk.conf`) to `kiosk-config/` in the deploy directory, and `includes/kiosk.yaml`
adds them to `IMAGE_BOOT_FILES`, so they land in `/boot/config` on the card. Each holds `CHANGE_ME`
where a site value goes, except `kiosk.conf`, which is a comment.

## How it fits

- Firmware settings are inert under full KMS. The image builds firmware KMS (`VC4DTBO = "vc4-fkms-v3d"`
  in `includes/kiosk.yaml`), so they set the firmware's own mode.
- The kiosk's mode is set on top by `kernel.video` in the kernel's embedded bootconfig, `panel-mode.bconf`
  ([`recipes-kernel/linux`](../../recipes-kernel/linux/README.md)).
- `config.txt` lives on the shared `/boot`, so a change here reaches a board only when its card is
  flashed ([`docs/updates.md`](../../../docs/updates.md) §"The shared /boot").

Part of [the display](../../../docs/display.md).

## Knobs

- `hdmi_force_hotplug`, `hdmi_group`, `hdmi_mode`: the heredoc in `do_deploy:append`.
- The templates: `files/kiosk-config/`; the card paths: `IMAGE_BOOT_FILES:append` in `includes/kiosk.yaml`.
- `VC4DTBO`: `includes/kiosk.yaml`, not this module.
