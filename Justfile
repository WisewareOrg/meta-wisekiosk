set dotenv-load := true

export PATH := justfile_directory() / ".venv/bin" + ":" + env("PATH")

machine := env('BENCH_MACHINE', 'raspberrypi0-wifi')

config := "kiosk-" + machine + ".yaml"

image-name := "core-image-base"

deploy-dir := "build/tmp-" + machine + "/deploy/images/" + machine

rootfs-file := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.ext4"

rootfs-tarball := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.tar.bz2"

rootfs-manifest := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.manifest"

spdx-archive := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.spdx.tar.zst"

vex-manifest := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.json"

cve-csv := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.cve.csv"

fleet-key := "kiosk-2027"

keys-root := justfile_directory() / "local/keys"

kiosk-bundle-file := deploy-dir + "/update-bundle-" + machine + ".raucb"

wic-file := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.wic.bz2"

fetched-dir := justfile_directory() / "build/fetched"

fetched-wic-file := fetched-dir / file_name(wic-file)

fetched-rootfs-file := fetched-dir / file_name(rootfs-file)

[private]
default: help

[doc("Print this help message")]
help:
    @just --list

[group('setup')]
[doc("Install the pre-commit hook for this checkout")]
install-hooks:
    git config core.hooksPath .githooks
    @echo "core.hooksPath -> .githooks (pre-commit runs the identity scan)"

[group('build')]
[doc("Build the kiosk image using kas")]
build:
    tools/kas-run.sh build {{config}}

[group('build')]
[doc("Open a shell in the build environment")]
shell:
    tools/kas-run.sh shell {{config}}

[group('build')]
[doc("Clean the build environment")]
clean:
    tools/kas-run.sh purge {{config}}

[group('build')]
[doc("Remove all build artifacts and sources, and start fresh")]
spotless: clean
    rm -rf build/ sources/

[group('build')]
[doc("Build the RAUC update bundle, which `just build` does not")]
kiosk-bundle:
    tools/kas-run.sh shell {{config}} -c "bitbake update-bundle"

[group('card')]
[doc("Flash the WIC image to an SD card, once it is shown to bake the fleet keyring")]
flash device:
    just _fetch-image {{fetched-dir}}
    tools/flash.py "{{device}}" "{{fetched-wic-file}}" "{{fetched-rootfs-file}}" "{{keys-root}}/{{fleet-key}}/signing.cert.pem"

[group('board')]
[doc("Stream a bundle to the board, install it and show slot state, without rebooting")]
kiosk-install board bundle:
    tools/kiosk-install.py {{board}} {{absolute_path(bundle)}}

[group('board')]
[doc("Roll back to the other slot; both slots mount the same /data, so it is unchanged")]
kiosk-rollback board:
    tools/kiosk-ssh.sh {{board}} 'rauc status mark-bad booted; fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT'
    @echo "Marked booted slot bad. Now: tools/kiosk-ssh.sh {{board}} 'systemctl reboot'"

[group('board')]
[doc("Rotate the signing key: keygen <outdir> [cn], build <new-keydir>, or run <board> <new-keydir>; run needs both arguments")]
[positional-arguments]
rotate *args:
    OLD_KEYDIR="{{keys-root}}/{{fleet-key}}" MACHINE="{{machine}}" tools/rotate.py "$@"

[group('board')]
[doc("Run the diagnostics bank against the board LG_ENV describes, as it is: just kiosk-diagnose [-k <name>] [-rP]")]
[positional-arguments]
kiosk-diagnose *args:
    uv run --locked pytest tests/diagnostics --lg-env "${LG_ENV:-/board/env.yaml}" "$@"

[group('look')]
[doc("Show whether the kiosk service is active, the booted slot and the boot-order counters")]
kiosk-status board:
    tools/kiosk-ssh.sh {{board}} 'systemctl is-active kiosk; rauc status; fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT'

[group('look')]
[doc("Read the panel's buffer into a PNG, and fail if it is blank")]
screenshot board out=(justfile_directory() / "local/kiosk-" + datetime("%Y%m%d-%H%M%S") + ".png"):
    python3 meta-wisekiosk/recipes-core/kiosk-drmgrab/kiosk-screenshot.py {{board}} {{absolute_path(out)}}

[group('check')]
[doc("Run every wise-ci check over this tree")]
check:
    uv run --locked wise-ci

[group('audit')]
[doc("Scan the last build's SBOM for CVEs: summary to stdout, full CSV beside the SBOM (needs network and git)")]
audit:
    just _audit

[private]
_audit:
    mise exec -- uv run --locked sbom-cve-check --sbom-path {{spdx-archive}} --yocto-vex-manifest {{vex-manifest}} --export-type summary --export-path - --export-type csv --export-path {{cve-csv}}

[private]
_fetch-image dest: build
    mkdir -p {{dest}}
    cp -P {{wic-file}} {{rootfs-file}} "$(realpath {{wic-file}})" "$(realpath {{rootfs-file}})" {{dest}}
