SUMMARY = "Persist the clock across restarts and A/B updates"
DESCRIPTION = "Binds systemd-timesyncd's saved clock onto /data, so a slot an update has written boots with a recent time, and keeps /usr/lib/clock-epoch dated, so PID 1 starts every boot's clock at the last time the appliance held."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://kiosk-timesync-dir.service file://10-persist-clock.conf \
    file://kiosk-clock-epoch-save.service file://kiosk-clock-epoch-save.timer \
    file://kiosk-clock-epoch-save.path \
    file://kiosk-clock-epoch-shutdown.service"
# scarthgap unpacks file:// SRC_URI straight into WORKDIR.
S = "${WORKDIR}"

inherit systemd

# The stager of the /data bind source, and the timer, journal-file and shutdown saves of
# /usr/lib/clock-epoch.
SYSTEMD_SERVICE:${PN} = "kiosk-timesync-dir.service kiosk-clock-epoch-save.timer kiosk-clock-epoch-save.path kiosk-clock-epoch-shutdown.service"
SYSTEMD_AUTO_ENABLE = "enable"

do_install() {
    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${WORKDIR}/kiosk-timesync-dir.service ${D}${systemd_system_unitdir}/
    install -m 0644 ${WORKDIR}/kiosk-clock-epoch-save.service ${D}${systemd_system_unitdir}/
    install -m 0644 ${WORKDIR}/kiosk-clock-epoch-save.timer ${D}${systemd_system_unitdir}/
    install -m 0644 ${WORKDIR}/kiosk-clock-epoch-save.path ${D}${systemd_system_unitdir}/
    install -m 0644 ${WORKDIR}/kiosk-clock-epoch-shutdown.service ${D}${systemd_system_unitdir}/

    install -d ${D}${systemd_system_unitdir}/systemd-timesyncd.service.d
    install -m 0644 ${WORKDIR}/10-persist-clock.conf ${D}${systemd_system_unitdir}/systemd-timesyncd.service.d/
}

FILES:${PN} += "\
    ${systemd_system_unitdir}/kiosk-timesync-dir.service \
    ${systemd_system_unitdir}/kiosk-clock-epoch-save.service \
    ${systemd_system_unitdir}/kiosk-clock-epoch-save.timer \
    ${systemd_system_unitdir}/kiosk-clock-epoch-save.path \
    ${systemd_system_unitdir}/kiosk-clock-epoch-shutdown.service \
    ${systemd_system_unitdir}/systemd-timesyncd.service.d/10-persist-clock.conf \
"
