SUMMARY = "Recovery script that reverses kiosk-hardware's boot trims"
DESCRIPTION = "A script that reverses kiosk-hardware's boot trims and reboots. Run by hand as /usr/sbin/kiosk-recover."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://kiosk-recover"
S = "${WORKDIR}"

do_install() {
    install -d ${D}${sbindir}
    install -m 0755 ${WORKDIR}/kiosk-recover ${D}${sbindir}/
}
