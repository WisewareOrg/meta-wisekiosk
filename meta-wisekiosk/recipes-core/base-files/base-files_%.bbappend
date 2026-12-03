# /boot holds the board's per-site config, including the Wi-Fi passphrase: mount it for root only.
# The fstab comes from meta-autonomos; this edits its /boot line in place and fails when the line is
# not the one expected.
do_install:append() {
    sed -i -E 's|^(/dev/mmcblk0p1[[:space:]]+/boot[[:space:]]+vfat[[:space:]]+)defaults([[:space:]])|\1defaults,fmask=0177,dmask=0077\2|' ${D}${sysconfdir}/fstab
    grep -Eq '^/dev/mmcblk0p1[[:space:]]+/boot[[:space:]]+vfat[[:space:]]+defaults,fmask=0177,dmask=0077[[:space:]]' ${D}${sysconfdir}/fstab \
        || bbfatal "base-files: the /boot line of fstab is not the one expected, so it was not made root-only"
}
