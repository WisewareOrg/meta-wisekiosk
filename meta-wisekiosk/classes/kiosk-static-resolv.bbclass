# Points /etc/resolv.conf at /run/kiosk/resolv.conf and masks systemd-resolved (kiosk-hardware).
# /boot is mounted for root only, so a tmpfiles.d entry copies the card's /boot/config/resolv.conf to
# /run/kiosk at boot, where the non-root readers (systemd-timesyncd, the backend) can read it.
# The nameserver is site configuration the card's owner edits, never baked into the image.
# A dangling symlink on a card without the file means DNS fails. The copy is made at boot, so a
# change to /boot/config/resolv.conf takes effect at the next boot.
#
# A rootfs postprocess, not a package: a package installing /etc/resolv.conf conflicts at
# do_rootfs with the package that already ships it as a symlink.
# /usr/lib/tmpfiles.d/systemd-resolve.conf carries `L! /etc/resolv.conf ...`; `L` creates only
# when the path does not exist and does not replace this symlink.

kiosk_set_static_resolv() {
    rm -f ${IMAGE_ROOTFS}${sysconfdir}/resolv.conf
    ln -s /run/kiosk/resolv.conf ${IMAGE_ROOTFS}${sysconfdir}/resolv.conf
    install -d ${IMAGE_ROOTFS}${sysconfdir}/tmpfiles.d
    printf '%s\n' \
        'C /run/kiosk/resolv.conf - - - - /boot/config/resolv.conf' \
        'z /run/kiosk/resolv.conf 0644 root root -' \
        > ${IMAGE_ROOTFS}${sysconfdir}/tmpfiles.d/kiosk-resolv.conf
}

# Bare name, no trailing `;`: image.bbclass uses the raw value as vardeps and splits it on
# whitespace, so a glued `func;` names no function and its body reaches no task hash.
ROOTFS_POSTPROCESS_COMMAND += "kiosk_set_static_resolv"
