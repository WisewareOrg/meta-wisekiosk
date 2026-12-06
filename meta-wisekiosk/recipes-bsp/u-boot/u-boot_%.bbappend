# Sets CONFIG_BOOTDELAY=0 in the generated .config; delete-then-append is idempotent across rebuilds.
# No uboot.env is built: boot.cmd.in saves the compiled-in default on a card with no uboot.env,
# and a saved env keeps its own value.
do_configure:append() {
    sed -i '/^CONFIG_BOOTDELAY=/d' ${B}/.config
    echo 'CONFIG_BOOTDELAY=0' >> ${B}/.config
}
