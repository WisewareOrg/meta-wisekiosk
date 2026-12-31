set dotenv-load := true

export PATH := justfile_directory() / ".venv/bin" + ":" + env("PATH")

machine := env('BENCH_MACHINE', 'raspberrypi0-wifi')

config := "kiosk-" + machine + ".yaml"

image-name := "core-image-base"

deploy-dir := "build/tmp-" + machine + "/deploy/images/" + machine

rootfs-tarball := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.tar.bz2"

rootfs-manifest := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.manifest"

spdx-archive := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.spdx.tar.zst"

vex-manifest := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.json"

cve-csv := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.cve.csv"

fleet-key := "kiosk-2027"

keys-root := justfile_directory() / "local/keys"

kiosk-bundle-file := deploy-dir + "/update-bundle-" + machine + ".raucb"

wic-file := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.wic.bz2"

jenkins-get := "curl --fail --show-error --variable %JENKINS_LOGIN --expand-user '{{JENKINS_LOGIN}}'"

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
    kas build {{config}}

[group('build')]
[doc("Open a shell in the build environment")]
shell:
    kas shell {{config}}

[group('build')]
[doc("Clean the build environment")]
clean:
    kas purge {{config}}

[group('build')]
[doc("Remove all build artifacts and sources, and start fresh")]
spotless: clean
    rm -rf build/ sources/

[group('build')]
[doc("Build the RAUC update bundle, which `just build` does not")]
kiosk-bundle:
    kas shell {{config}} -c "bitbake update-bundle"

[group('card')]
[doc("Write the card image Jenkins built from a commit: the full commit hash, then the card's device")]
flash commit device:
    #!/bin/sh
    set -eu
    image="{{machine}}-{{commit}}.wic"
    run="$({{jenkins-get}} --silent --globoff --get "${JENKINS_FOLDER_URL:?}/api/xml?tree=jobs[builds[url,artifacts[fileName]],jobs[builds[url,artifacts[fileName]]]]&wrapper=run" --data-urlencode "xpath=(//build[artifact/fileName='$image.bz2'])[1]/url/text()")"
    [ "$run" != "<run/>" ] || { echo "Jenkins has no {{machine}} card image of commit {{commit}}" >&2; exit 1; }
    run="${run#<run>}"
    rm -rf build/card
    {{jenkins-get}} --fail-early --create-dirs --output-dir build/card --remote-name "${run%</run>}artifact/build/out/$image.{bz2,bmap}"
    sudo ${SUDO_ASKPASS:+-A} .venv/bin/python -B -m bmaptool copy --removable-device "build/card/$image.bz2" "{{device}}"
    sudo ${SUDO_ASKPASS:+-A} dd if=/dev/zero of="{{device}}" bs=512 seek=2048 count=1 conv=fsync status=none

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
    mise exec -- uv run --locked sbom-cve-check --sbom-path {{spdx-archive}} --yocto-vex-manifest {{vex-manifest}} --export-type summary --export-path - --export-type csv --export-path {{cve-csv}}
