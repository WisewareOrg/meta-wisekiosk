# Deploys the per-board config templates; includes/kiosk.yaml adds them to IMAGE_BOOT_FILES, which puts
# them in /boot/config on the card.
FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI += "file://kiosk-config/wpa_supplicant.conf \
            file://kiosk-config/hostname \
            file://kiosk-config/resolv.conf \
            file://kiosk-config/kiosk.conf"

# Appends firmware HDMI settings to config.txt: forced hotplug, CEA 1080p60 (group 1, mode 16).
# Firmware settings are inert under full KMS; this image builds firmware KMS (VC4DTBO =
# "vc4-fkms-v3d"), and kernel.video in panel-mode.bconf sets the kiosk's mode on top.
do_deploy:append() {
    CONFIG=${DEPLOYDIR}/${BOOTFILES_DIR_NAME}/config.txt
    cat >> $CONFIG <<'RPICFG'

# --- kiosk display: carried from the Raspbian configuration ---
hdmi_force_hotplug=1
hdmi_group=1
hdmi_mode=16
RPICFG

    install -d ${DEPLOYDIR}/kiosk-config
    for f in wpa_supplicant.conf hostname resolv.conf kiosk.conf; do
        install -m 0644 ${WORKDIR}/kiosk-config/$f ${DEPLOYDIR}/kiosk-config/$f
    done
}
