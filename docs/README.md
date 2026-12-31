# Documentation index

Every tracked Markdown document outside a top-level dot-directory has exactly one row here, and the
row names what the document guarantees and what it leaves to another. A fact has one home: a
document that states it. Any other document cites it. A row ending in `/` claims every document
beneath that directory. The `.claude/` skills and the `.githooks/README.md` hold machinery for an
agent and for the commit hook, and are not indexed.

| Document | Guarantees | Excludes |
|---|---|---|
| [`../README.md`](../README.md) | What the repository is, how its parts fit, and how to run its checks | Each document's own subject (the rows below); how a change is proposed (the organization guide) |
| [`decisions/`](decisions/README.md) | Which choices took a trade study, what was rejected, and why: the decision records, their template and their index | What a document states about the image as built (`image.md`) |
| [`../CLAUDE.md`](../CLAUDE.md) | The rules an AI agent works under here | What the repository is and how to run it (`../README.md`); how a change is proposed (the organization guide) |
| [`image.md`](image.md) | How the image is built: kas, layers and pins, the build host, the build stamp and the reproducibility gate | How a board is updated (`updates.md`); what the image is made of (`security.md`) |
| [`display.md`](display.md) | How the page reaches the panel: WPE WebKit on DRM, the launcher, the consoles | How the image is built (`image.md`); the board hardware (`device.md`) |
| [`updates.md`](updates.md) | How a board is updated and falls back: RAUC A/B, bundles, the shared `/boot`, the signing key and its rotation | How the image is built (`image.md`); how a card is configured (`device.md`) |
| [`device.md`](device.md) | The board: configuring a card, boot, network, time, logs, memory, getting in | How a board is updated (`updates.md`); how the page is drawn (`display.md`) |
| [`security.md`](security.md) | What the image is made of, which packages carry published vulnerabilities, and how findings are handled | How the image is built (`image.md`); the verification tiers (`testing.md`) |
| [`departures.md`](departures.md) | Each rule of the organization's standards this repository does not apply, to what, why, and its acceptance | What a check does (`../README.md`); what each tier proves (`testing.md`); a trade study (`decisions/`) |
| [`testing.md`](testing.md) | What each testing tier proves, how the Jenkins pipeline runs it, and how a test is written | What the appliance owes (`requirements/README.md`); how the image is built (`image.md`) |
| [`requirements/README.md`](requirements/README.md) | What the appliance owes its viewer and operator, and which check verifies each | How each tier is run (`testing.md`); a trade study (`decisions/`) |
| [`../tests/replay/README.md`](../tests/replay/README.md) | What a replay set holds, and how one is re-recorded | What each tier proves (`testing.md`); the proxy fixture itself (WiseBenchManager) |
| [`../meta-wisekiosk/classes/`](../meta-wisekiosk/classes/README.md) | The build stamp's cache-safety class and the static `/etc/resolv.conf` | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/lib/wisekiosk/`](../meta-wisekiosk/lib/wisekiosk/README.md) | How many compile jobs WebKit runs, from the build host's cores and memory | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-browser/wpewebkit/`](../meta-wisekiosk/recipes-browser/wpewebkit/README.md) | The engine's CVE names, for the vulnerability scan | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-bsp/bootfiles/`](../meta-wisekiosk/recipes-bsp/bootfiles/README.md) | Firmware HDMI settings in `config.txt` | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-bsp/u-boot/`](../meta-wisekiosk/recipes-bsp/u-boot/README.md) | U-Boot: no boot delay, the hardware watchdog, the start counting and the backup of the slot settings | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-connectivity/openssh/`](../meta-wisekiosk/recipes-connectivity/openssh/README.md) | One ssh host key instead of three | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-connectivity/wpa-supplicant/`](../meta-wisekiosk/recipes-connectivity/wpa-supplicant/README.md) | The WiFi unit, reading its credentials from `/boot/config` | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/bundles/`](../meta-wisekiosk/recipes-core/bundles/README.md) | The adaptive update bundle and its post-install hook | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/images/`](../meta-wisekiosk/recipes-core/images/README.md) | The rootfs image, sized to its content | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-bootprof/`](../meta-wisekiosk/recipes-core/kiosk-bootprof/README.md) | The boot profiler, and how a profile is taken and read | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-cpufreq/`](../meta-wisekiosk/recipes-core/kiosk-cpufreq/README.md) | The CPU frequency cap | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-drmgrab/`](../meta-wisekiosk/recipes-core/kiosk-drmgrab/README.md) | The screen reader behind screenshots | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-hardware/`](../meta-wisekiosk/recipes-core/kiosk-hardware/README.md) | Boot trims, the watchdog, panic and out-of-memory settings | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-journal/`](../meta-wisekiosk/recipes-core/kiosk-journal/README.md) | The persistent journal on `/data` | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-netcheck/`](../meta-wisekiosk/recipes-core/kiosk-netcheck/README.md) | The network check that gates marking a slot good | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-provision/`](../meta-wisekiosk/recipes-core/kiosk-provision/README.md) | Checking and applying the card's configuration at boot | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-recover/`](../meta-wisekiosk/recipes-core/kiosk-recover/README.md) | The script that reverses the boot trims for debugging | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-session/`](../meta-wisekiosk/recipes-core/kiosk-session/README.md) | The browser launcher and its unit | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-soak/`](../meta-wisekiosk/recipes-core/kiosk-soak/README.md) | The memory and load sampler, and how to read it | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-timesync-persist/`](../meta-wisekiosk/recipes-core/kiosk-timesync-persist/README.md) | The clock a boot starts at, saved across restarts and updates | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/kiosk-wifi-reload/`](../meta-wisekiosk/recipes-core/kiosk-wifi-reload/README.md) | The WiFi driver reload when the chip fails to start at boot | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/rauc/`](../meta-wisekiosk/recipes-core/rauc/README.md) | RAUC's slot table, compatible and keyring path | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-core/udev/`](../meta-wisekiosk/recipes-core/udev/README.md) | The add-on-hardware udev rules removed | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-devtools/nodejs/`](../meta-wisekiosk/recipes-devtools/nodejs/README.md) | The Node.js the app's frontend builds with | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-extended/zram/`](../meta-wisekiosk/recipes-extended/zram/README.md) | Compressed swap in RAM | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-kernel/linux/`](../meta-wisekiosk/recipes-kernel/linux/README.md) | The kernel's patches and configuration | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-support/icu/`](../meta-wisekiosk/recipes-support/icu/README.md) | The trimmed ICU locale data | Another recipe or layer part; how the image is built (`image.md`) |
| [`../meta-wisekiosk/recipes-wisekiosk/wisekiosk/`](../meta-wisekiosk/recipes-wisekiosk/wisekiosk/README.md) | The WiseKiosk application, built from source | Another recipe or layer part; how the image is built (`image.md`) |
