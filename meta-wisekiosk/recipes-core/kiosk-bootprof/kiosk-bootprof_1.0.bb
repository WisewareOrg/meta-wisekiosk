SUMMARY = "Boot profiler: per-window CPU, disk I/O and module load order"
DESCRIPTION = "A boot-time CPU and disk-I/O sampler and its analyzer, installed in the image at /usr/bin."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://kiosk-bootprof.c"
# scarthgap unpacks file:// SRC_URI straight into WORKDIR.
S = "${WORKDIR}"

do_compile() {
    ${CC} ${CFLAGS} ${LDFLAGS} -O2 -Wall -Wextra -o kiosk-bootprof ${S}/kiosk-bootprof.c
}

do_install() {
    install -d ${D}${bindir}
    install -m 0755 kiosk-bootprof ${D}${bindir}/kiosk-bootprof
}
