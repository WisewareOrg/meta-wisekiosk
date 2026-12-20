SUMMARY = "Apply the site configuration from /boot/config at boot, through cleaned copies in /run/kiosk"
DESCRIPTION = "A boot-time oneshot that copies the four site files from /boot/config into /run/kiosk with a leading BOM and CRLF stripped, sets the hostname from the copy, keeps the machine-id on /data and seeds the app's config.json. The image carries no site configuration."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://kiosk-provision file://kiosk-provision.service file://kiosk-seed-config"
S = "${WORKDIR}"

inherit systemd
SYSTEMD_SERVICE:${PN} = "kiosk-provision.service"
SYSTEMD_AUTO_ENABLE = "enable"

do_install() {
    install -d ${D}${bindir}
    install -m 0755 ${WORKDIR}/kiosk-provision ${D}${bindir}/
    install -m 0755 ${WORKDIR}/kiosk-seed-config ${D}${bindir}/
    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${WORKDIR}/kiosk-provision.service ${D}${systemd_system_unitdir}/
}

FILES:${PN} += "${bindir}/kiosk-provision ${bindir}/kiosk-seed-config ${systemd_system_unitdir}/kiosk-provision.service"
