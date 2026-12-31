SUMMARY = "WiseKiosk frontend: the static bundle the kiosk displays"
DESCRIPTION = "The Svelte bundle vite builds from the app's source, with its API client and config types generated at build, served from /srv/kiosk by wisekiosk-backend."

require wisekiosk-src.inc

LIC_FILES_CHKSUM = "file://LICENSE;md5=ff8f37ef1b2dd140232b20d67501377f"

# Build-host only, no `inherit npm`: the output is the vite bundle, never a node package.
DEPENDS = "nodejs-binary-native"

S = "${WORKDIR}/git"

# The app's packages, each checked against its package-lock.json.
do_compile[network] = "1"

do_compile() {
    cd ${S}/frontend
    npm ci --ignore-scripts --no-audit --no-fund --cache ${WORKDIR}/npm-cache
    # orval emits through prettier; fail when it does not resolve.
    node --input-type=module -e "await import('prettier')" || bbfatal "prettier not importable; orval would emit unformatted code"
    node node_modules/orval/dist/bin/orval.mjs
    node node_modules/json-schema-to-typescript/dist/src/cli.js --input src/config/schema.json --output src/config/types.ts --additionalProperties false
    node node_modules/vite/bin/vite.js build
}

do_install() {
    install -d ${D}/srv/kiosk
    cp -R --no-dereference --preserve=mode,timestamps ${S}/frontend/dist/. ${D}/srv/kiosk/

    # config.json is a symlink into /data; the backend serves this tree per request through
    # http.Dir, which follows it. kiosk-seed-config seeds it from the example installed below.
    ln -s /data/config/config.json ${D}/srv/kiosk/config.json

    install -D -m 0644 ${S}/deploy/config.example.json ${D}${datadir}/wisekiosk/config.example.json
}

FILES:${PN} = "/srv/kiosk"
FILES:${PN} += "${datadir}/wisekiosk"
