set dotenv-load := true

export py := if path_exists(justfile_directory() / ".venv/bin/python3") == "true" { justfile_directory() / ".venv/bin/python3" } else { "python3" }

machine := env('MACHINE', 'raspberrypi0-wifi')

config := env('KAS_CONFIG', 'kiosk-zero-w.yaml')

image-name := "core-image-base"

rootfs-file := "build/tmp-" + machine + "/deploy/images/" + machine + "/" + image-name + "-" + machine + ".rootfs.ext4"

kiosk-host := env('KIOSK_HOST', '')

fleet-key := "kiosk-2026"

keys-root := justfile_directory() / "local/keys"

kiosk-bundle-file := "build/tmp-" + machine + "/deploy/images/" + machine + "/update-bundle-" + machine + ".raucb"

wic-file := "build/tmp-" + machine + "/deploy/images/" + machine + "/" + image-name + "-" + machine + ".rootfs.wic.bz2"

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
    tools/kas-run.sh build {{config}}

[group('build')]
[doc("Open a shell in the build environment")]
shell:
    tools/kas-run.sh shell {{config}}

[group('build')]
[doc("Clean the build environment")]
clean:
    kas-container purge {{config}}

[group('build')]
[doc("Remove all build artifacts and sources, and start fresh")]
spotless: clean
    rm -rf build/
    rm -rf sources/

[group('build')]
[doc("Build the RAUC update bundle, which `just build` does not")]
kiosk-bundle kconfig="kiosk-zero-w.yaml":
    tools/kas-run.sh shell {{kconfig}} -c "bitbake update-bundle"

[group('card')]
[doc("Provision a reachable device's /data from secrets.yaml")]
provision-device host=kiosk-host:
    tools/provision.sh device {{host}}

[group('card')]
[doc("Flash the WIC image to an SD card, once it is shown to bake the fleet keyring")]
flash device:
    tools/flash.sh "{{device}}" "{{wic-file}}" "{{rootfs-file}}" "{{keys-root}}/{{fleet-key}}/signing.cert.pem"

[group('card')]
[doc("Mount a fresh card's /data (partition 4), provision it from secrets.yaml, unmount")]
provision-fresh-card device mountpoint="/mnt/kiosk-data":
    tools/provision-fresh-card.sh {{device}} {{mountpoint}}

[group('board')]
[doc("Refuse a delivery that cannot work: a missing file, the reproducibility gate, slot size")]
kiosk-preflight image=rootfs-file bundle=kiosk-bundle-file host=kiosk-host:
    tools/kiosk-preflight.sh {{host}} {{image}} {{bundle}}

[group('board')]
[doc("Stream a bundle to the board, install it and show slot state, without rebooting")]
kiosk-install host=kiosk-host bundle=kiosk-bundle-file:
    tools/kiosk-install.sh {{host}} {{bundle}}

[group('board')]
[doc("Reboot the board and wait for the kiosk to answer again")]
kiosk-reboot host=kiosk-host timeout="300": && (kiosk-status host)
    tools/kiosk-reboot.sh {{host}} {{timeout}}

[group('board')]
[doc("Build the bundle, preflight, and install it on the device")]
kiosk-ota host=kiosk-host kconfig="kiosk-zero-w.yaml": (kiosk-bundle kconfig) (kiosk-preflight rootfs-file kiosk-bundle-file host) (kiosk-install host kiosk-bundle-file)
    @echo "Delivered and installed. Verify, then: just kiosk-reboot {{host}}"

[group('board')]
[doc("Roll back to the other slot; both slots mount the same /data, so it is unchanged")]
kiosk-rollback host=kiosk-host:
    tools/kiosk-ssh.sh {{host}} 'rauc status mark-bad booted; fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT'
    @echo "Marked booted slot bad. Now: just kiosk-reboot {{host}}"

[group('board')]
[doc("Generate a new RAUC signing key (gitignored, never committed)")]
rotate-keygen name=fleet-key:
    tools/rauc-keygen.sh "{{keys-root}}/{{name}}"

[group('board')]
[doc("Install this host's SSH pubkey on a device")]
rotate-provision-ssh host=kiosk-host:
    tools/rauc-provision-ssh.sh "{{host}}"

[group('board')]
[doc("Build the transition and end-state bundles for a rotation; OLD_KEYDIR is the fleet-key directory")]
rotate-build name=fleet-key:
    OLD_KEYDIR="{{keys-root}}/{{fleet-key}}" tools/rauc-rotate-build.sh "{{keys-root}}/{{name}}" {{config}}

[group('board')]
[doc("Rotate the signing key on one device (transition then end-state)")]
rotate-run host name=fleet-key *flags:
    tools/rauc-rotate.sh "{{host}}" "{{keys-root}}/{{name}}" {{flags}}

[group('board')]
[doc("Verify a device trusts the new key (--empirical for the bundle test)")]
rotate-verify host name=fleet-key *flags:
    tools/rauc-rotate-verify.sh "{{host}}" "{{keys-root}}/{{name}}/signing.cert.pem" {{flags}}

[group('look')]
[doc("Show whether the kiosk service is active, the booted slot and the boot-order counters")]
kiosk-status host=kiosk-host:
    tools/kiosk-ssh.sh {{host}} 'systemctl is-active kiosk; rauc status; fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT'

[group('look')]
[doc("Sweep a /24 and report Raspberry Pi OUIs from the best neighbour table available")]
find cidr:
    tools/kiosk-find.sh {{cidr}}

[group('look')]
[doc("Read the panel's buffer into a PNG, and fail if it is blank")]
screenshot host=kiosk-host out="":
    {{py}} meta-wisekiosk/recipes-core/kiosk-drmgrab/kiosk-screenshot.py {{host}} {{out}}

[group('audit')]
[doc("Report the CVE findings from the last audit build (skips if unbuilt); --layer/--exclude/--min-cvss narrow the detail")]
cve *args:
    {{py}} tools/cve-report.py check {{args}}

[group('audit')]
[doc("Report the SBOM the last build emitted (skips if unbuilt)")]
sbom:
    {{py}} tools/sbom-report.py check

[group('audit')]
[doc("Second-source findings the CVE manifest does not carry (skips if unbuilt)")]
cve-scan:
    {{py}} tools/cve-scan.py check

[group('audit')]
[doc("Report what changed in the CVE picture since the previous audit build (skips if <2)")]
cve-delta:
    {{py}} tools/cve-delta.py check

[group('audit')]
[doc("Re-judge the kernel's CVE findings against the sources this config compiles (skips if unbuilt)")]
kernel-cve *args:
    {{py}} tools/kernel-cve.py check {{args}}

[group('audit')]
[doc("Report which pinned upstream repos have fallen behind their branch head (needs network)")]
currency:
    {{py}} tools/layer-currency.py check

[group('audit')]
[doc("Report where a PREFERRED_VERSION selects an older recipe than the pinned layer already ships (offline)")]
preferred-version:
    {{py}} tools/preferred-version.py check

[group('audit')]
[doc("Report which unpatched CVEs bumping one pin would plausibly close (offline; --fetch to update sources/)")]
gap repo *args:
    {{py}} tools/layer-currency.py gap {{repo}} {{args}}

[group('audit')]
[doc("Build with cve-check inherited: CVE manifest beside the image, snapshot in ~/.cache/wisekiosk")]
cve-build:
    tools/kas-run.sh build {{config}}:includes/cve-audit.yaml
    {{py}} tools/cve-delta.py snapshot
