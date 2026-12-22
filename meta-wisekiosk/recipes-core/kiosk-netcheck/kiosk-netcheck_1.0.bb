SUMMARY = "Withhold RAUC good-marking when a boot comes up with no usable LAN, and recover a WiFi chip that fails at boot"
DESCRIPTION = "A oneshot ordered before boot-complete.target that withholds marking the booted slot good until the LAN answers, and a service that reloads the WiFi driver when the chip fails to take its firmware at boot."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://kiosk-netcheck file://kiosk-netcheck.service file://kiosk-slots.sh file://kiosk-wifi-reload file://kiosk-wifi-reload.service file://kiosk-wifi-reload.timer file://90-kiosk-wifi-reload.rules"
# scarthgap unpacks file:// SRC_URI straight into WORKDIR.
S = "${WORKDIR}"

inherit systemd

SYSTEMD_SERVICE:${PN} = "kiosk-netcheck.service kiosk-wifi-reload.timer"
SYSTEMD_AUTO_ENABLE = "enable"

# ip and ping are busybox applets; fw_printenv is in libubootenv-bin, which lib_package splits
# out of libubootenv.
RDEPENDS:${PN} = "busybox kmod libubootenv-bin rauc systemd udev"

do_install() {
    install -d ${D}${bindir}
    install -m 0755 ${WORKDIR}/kiosk-netcheck ${D}${bindir}/

    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${WORKDIR}/kiosk-netcheck.service ${D}${systemd_system_unitdir}/

    install -d ${D}${nonarch_libdir}/kiosk-netcheck
    install -m 0644 ${WORKDIR}/kiosk-slots.sh ${D}${nonarch_libdir}/kiosk-netcheck/

    install -m 0755 ${WORKDIR}/kiosk-wifi-reload ${D}${bindir}/
    install -m 0644 ${WORKDIR}/kiosk-wifi-reload.service ${D}${systemd_system_unitdir}/
    install -m 0644 ${WORKDIR}/kiosk-wifi-reload.timer ${D}${systemd_system_unitdir}/

    install -d ${D}${nonarch_base_libdir}/udev/rules.d
    install -m 0644 ${WORKDIR}/90-kiosk-wifi-reload.rules ${D}${nonarch_base_libdir}/udev/rules.d/
}

FILES:${PN} += " \
    ${bindir}/kiosk-netcheck \
    ${bindir}/kiosk-wifi-reload \
    ${systemd_system_unitdir}/kiosk-netcheck.service \
    ${systemd_system_unitdir}/kiosk-wifi-reload.service \
    ${systemd_system_unitdir}/kiosk-wifi-reload.timer \
    ${nonarch_libdir}/kiosk-netcheck/kiosk-slots.sh \
    ${nonarch_base_libdir}/udev/rules.d/90-kiosk-wifi-reload.rules \
"
