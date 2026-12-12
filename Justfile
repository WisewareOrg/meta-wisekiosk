set dotenv-load := true

export PATH := justfile_directory() / ".venv/bin" + ":" + env("PATH")

# PATH without the venv's bin, so the host's bench runs rather than the venv's copy
host-path := replace(env('PATH'), justfile_directory() / ".venv/bin:", "")

machine := env('BENCH_MACHINE', 'raspberrypi0-wifi')

config := "kiosk-" + machine + ".yaml"

image-name := "core-image-base"

deploy-dir := "build/tmp-" + machine + "/deploy/images/" + machine

rootfs-file := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.ext4"

rootfs-tarball := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.tar.bz2"

rootfs-manifest := deploy-dir + "/" + image-name + "-" + machine + ".rootfs.manifest"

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
    uv run --locked bench exec build -- uv run --locked kas-container purge {{config}}

[group('build')]
[doc("Remove all build artifacts and sources, and start fresh")]
spotless: clean
    uv run --locked bench exec build -- rm -rf build/ sources/
    rm -rf build/fetched build/rotation

[group('build')]
[doc("Build the RAUC update bundle, which `just build` does not")]
kiosk-bundle:
    uv run --locked bench exec build -- tools/kas-run.sh shell {{config}} -c "bitbake update-bundle"

[group('card')]
[doc("Flash the WIC image to an SD card, once it is shown to bake the fleet keyring")]
flash device:
    uv run --locked bench exec build -- just _fetch-image {{fetched-dir}}
    tools/flash.sh "{{device}}" "{{fetched-wic-file}}" "{{fetched-rootfs-file}}" "{{keys-root}}/{{fleet-key}}/signing.cert.pem"

[group('board')]
[doc("Stream a bundle to the board, install it and show slot state, without rebooting")]
kiosk-install board bundle:
    uv run --locked bench exec {{board}} -- tools/kiosk-install.sh {{board}} {{absolute_path(bundle)}}

[group('board')]
[doc("Roll back to the other slot; both slots mount the same /data, so it is unchanged")]
kiosk-rollback board:
    uv run --locked bench exec {{board}} -- tools/kiosk-ssh.sh {{board}} 'rauc status mark-bad booted; fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT'
    @echo "Marked booted slot bad. Now: uv run --locked bench exec {{board}} -- tools/kiosk-ssh.sh {{board}} 'systemctl reboot'"

[group('board')]
[doc("Rotate the signing key: keygen <outdir> [cn], build <new-keydir>, or run <board> <new-keydir>; run needs both arguments and holds the board's labgrid place")]
[positional-arguments]
rotate *args:
    OLD_KEYDIR="{{keys-root}}/{{fleet-key}}" MACHINE="{{machine}}" tools/rotate.sh "$@"

[group('board')]
[doc("Run the diagnostics bank against the board as it is, never building: just kiosk-diagnose <board> [-k <name>] [-rP]")]
[positional-arguments]
kiosk-diagnose board *args:
    shift; PATH={{quote(host-path)}} bench test --board {{quote(board)}} -C {{quote(justfile_directory())}} --skip-build HEAD -- tests/diagnostics --deselect tests/target_suite "$@"

[group('look')]
[doc("Show whether the kiosk service is active, the booted slot and the boot-order counters")]
kiosk-status board:
    uv run --locked bench exec {{board}} -- tools/kiosk-ssh.sh {{board}} 'systemctl is-active kiosk; rauc status; fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT'

[group('look')]
[doc("Read the panel's buffer into a PNG, and fail if it is blank")]
screenshot board out=(justfile_directory() / "local/kiosk-" + datetime("%Y%m%d-%H%M%S") + ".png"):
    uv run --locked bench exec {{board}} -- python3 meta-wisekiosk/recipes-core/kiosk-drmgrab/kiosk-screenshot.py {{board}} {{absolute_path(out)}}

[group('check')]
[doc("Run wise-ci's check-reqs over docs/requirements, citation stage included")]
check-reqs:
    mkdir -p build && touch build/.doorstop.skip-all
    uv run --locked check-reqs --root docs/requirements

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
    uv run --locked bench exec build -- uv run --locked python3 tools/cve-scan.py check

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
_fetch-image dest: build
    mkdir -p {{dest}}
    cp -P {{wic-file}} {{rootfs-file}} "$(realpath {{wic-file}})" "$(realpath {{rootfs-file}})" {{dest}}
