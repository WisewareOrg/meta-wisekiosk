# Renovate rewrites these two lines by pattern (renovate.json): keep their spelling.
LINUX_VERSION = "6.12.122"
SRCREV_machine = "fefecb86ee4660ce19924b2d36c61c8e5a9e883e"

FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

# brcmfmac SDIO: mainline 52e8726d6782 (v6.14) adds an `if (!sgl)` check, so running off the end
# of the scatterlist returns -ENOMEM instead of dereferencing NULL.
SRC_URI += " file://brcmfmac-52e8726d6782.patch"
# brcmfmac: a failed station connect names the BSS it was for.
SRC_URI += " file://0001-wifi-brcmfmac-report-requested-bssid-on-connect-failure.patch"

# Soft-lockup detector, panicking into pstore, at the kernel's default threshold.
SRC_URI += " file://lockup-detect.cfg"

# pstore ftrace zone, sized by the patch when the device tree gives none.
SRC_URI += " file://pstore-ftrace.cfg"
SRC_URI += " file://0001-pstore-ram-default-ftrace-zone.patch"

# The HDMI mode, set by an embedded bootconfig (video= on the kernel command line; arm64 has no
# CMDLINE_EXTEND). The fragment names the file relative to the kernel source tree, where it is installed;
# WPE shows its page at the mode it finds set.
SRC_URI += " file://panel-mode.cfg file://panel-mode.bconf"

do_configure:prepend() {
    install -m 0644 ${WORKDIR}/panel-mode.bconf ${S}/panel-mode.bconf
}

# Subsystems this board has no device or user for, and fewer devices at coldplug.
SRC_URI += " file://board.cfg"

# Kernel debug information, with modules installed uncompressed.
SRC_URI += " file://debug-info.cfg"

# ccache rewrites each assembler source to a path relative to B, which gcc passes to gas;
# this maps that path to KERNEL_SRC_PATH, as KERNEL_CC's prefix maps do for C.
KIOSK_KERNEL_SRC_FROM_B = "${@os.path.relpath(d.getVar('STAGING_KERNEL_DIR'), d.getVar('B'))}"
KERNEL_EXTRA_ARGS += "KAFLAGS=-Wa,--debug-prefix-map=${KIOSK_KERNEL_SRC_FROM_B}=${KERNEL_SRC_PATH}"
