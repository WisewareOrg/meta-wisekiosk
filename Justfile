set dotenv-load := true

export PATH := justfile_directory() / ".venv/bin" + ":" + env("PATH")

machine := env('MACHINE', 'raspberrypi0-wifi')

config := env('KAS_CONFIG', 'kiosk-zero-w.yaml')

image-name := "core-image-base"

rootfs-file := "build/tmp-" + machine + "/deploy/images/" + machine + "/" + image-name + "-" + machine + ".rootfs.ext4"

kiosk-host := env('KIOSK_HOST', '')

fleet-key := "kiosk-2027"

keys-root := justfile_directory() / "local/keys"

kiosk-bundle-file := "build/tmp-" + machine + "/deploy/images/" + machine + "/update-bundle-" + machine + ".raucb"

wic-file := "build/tmp-" + machine + "/deploy/images/" + machine + "/" + image-name + "-" + machine + ".rootfs.wic.bz2"

fetched-dir := justfile_directory() / "build/fetched"

fetched-bundle-file := fetched-dir / file_name(kiosk-bundle-file)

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
[doc("Build the kiosk image using kas-container")]
build:
    uv run --locked bench exec build -- tools/kas-run.sh build {{config}}

[group('build')]
[doc("Open a shell in the build environment")]
shell:
    uv run --locked bench exec build -- tools/kas-run.sh shell {{config}}

[group('build')]
[doc("Clean the build environment")]
clean:
    uv run --locked bench exec build -- kas-container purge {{config}}

[group('build')]
[doc("Remove all build artifacts and sources, and start fresh")]
spotless: clean
    uv run --locked bench exec build -- rm -rf build/ sources/

[group('build')]
[doc("Build the RAUC update bundle, which `just build` does not")]
kiosk-bundle kconfig="kiosk-zero-w.yaml":
    uv run --locked bench exec build -- tools/kas-run.sh shell {{kconfig}} -c "bitbake update-bundle"

[group('card')]
[doc("Flash the WIC image to an SD card, once it is shown to bake the fleet keyring")]
flash device:
    uv run --locked bench exec build -- just _fetch-image {{fetched-dir}}
    tools/flash.sh "{{device}}" "{{fetched-wic-file}}" "{{fetched-rootfs-file}}" "{{keys-root}}/{{fleet-key}}/signing.cert.pem"

[group('board')]
[doc("Stream a bundle to the board, install it and show slot state, without rebooting")]
kiosk-install host=kiosk-host bundle=fetched-bundle-file:
    tools/kiosk-install.sh {{host}} {{bundle}}

[group('board')]
[doc("Build the bundle and install it on the device")]
kiosk-ota host=kiosk-host kconfig="kiosk-zero-w.yaml":
    uv run --locked bench exec build -- just _fetch-bundle {{fetched-bundle-file}} {{kconfig}}
    tools/kiosk-install.sh {{host}} {{fetched-bundle-file}}

[group('board')]
[doc("Roll back to the other slot; both slots mount the same /data, so it is unchanged")]
kiosk-rollback host=kiosk-host:
    tools/kiosk-ssh.sh {{host}} 'rauc status mark-bad booted; fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT'
    @echo "Marked booted slot bad. Now: tools/kiosk-ssh.sh {{host}} 'systemctl reboot'"

[group('board')]
[doc("Rotate the signing key: keygen <outdir> [cn], build <new-keydir>, or run <host> <new-keydir>; run needs both arguments and holds the board's labgrid place")]
[positional-arguments]
rotate *args:
    OLD_KEYDIR="{{keys-root}}/{{fleet-key}}" MACHINE="{{machine}}" tools/rotate.sh "$@"

[group('look')]
[doc("Show whether the kiosk service is active, the booted slot and the boot-order counters")]
kiosk-status host=kiosk-host:
    tools/kiosk-ssh.sh {{host}} 'systemctl is-active kiosk; rauc status; fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT'

[group('look')]
[doc("Read the panel's buffer into a PNG, and fail if it is blank")]
screenshot host=kiosk-host out="":
    python3 meta-wisekiosk/recipes-core/kiosk-drmgrab/kiosk-screenshot.py {{host}} {{out}}

[group('audit')]
[doc("Report the CVE findings from the last audit build (skips if unbuilt); --layer/--exclude/--min-cvss narrow the detail")]
cve *args:
    uv run --locked bench exec build -- python3 tools/cve-report.py check {{args}}

[group('audit')]
[doc("Report the SBOM the last build emitted (skips if unbuilt)")]
sbom:
    uv run --locked bench exec build -- python3 tools/sbom-report.py check

[group('audit')]
[doc("Second-source findings the CVE manifest does not carry (skips if unbuilt)")]
cve-scan:
    uv run --locked bench exec build -- python3 tools/cve-scan.py check

[group('audit')]
[doc("Report what changed in the CVE picture since the previous audit build (skips if <2)")]
cve-delta:
    uv run --locked bench exec build -- python3 tools/cve-delta.py check

[group('audit')]
[doc("Re-judge the kernel's CVE findings against the sources this config compiles (skips if unbuilt)")]
kernel-cve *args:
    uv run --locked bench exec build -- python3 tools/kernel-cve.py check {{args}}

[group('audit')]
[doc("Report which pinned upstream repos have fallen behind their branch head (needs network)")]
currency:
    uv run --locked bench exec build -- python3 tools/layer-currency.py check

[group('audit')]
[doc("Report where a PREFERRED_VERSION selects an older recipe than the pinned layer already ships (offline)")]
preferred-version:
    uv run --locked bench exec build -- python3 tools/preferred-version.py check

[group('audit')]
[doc("Report which unpatched CVEs bumping one pin would plausibly close (offline; --fetch to update sources/)")]
gap repo *args:
    uv run --locked bench exec build -- python3 tools/layer-currency.py gap {{repo}} {{args}}

[group('audit')]
[doc("Build with cve-check inherited: CVE manifest beside the image, snapshot in ~/.cache/wisekiosk")]
cve-build:
    uv run --locked bench exec build -- just _cve-build

[private]
_cve-build:
    tools/kas-run.sh build {{config}}:includes/cve-audit.yaml
    python3 tools/cve-delta.py snapshot

[private]
_fetch-bundle dest kconfig: (kiosk-bundle kconfig)
    mkdir -p {{parent_directory(dest)}}
    cp -L {{kiosk-bundle-file}} {{dest}}

[private]
_fetch-image dest: build
    mkdir -p {{dest}}
    cp -L {{wic-file}} {{rootfs-file}} {{dest}}
