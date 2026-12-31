SUMMARY = "WiseKiosk backend: serves the frontend bundle and the API on :8080"
DESCRIPTION = "The Go server that serves the frontend bundle from /srv/kiosk at request time, its configuration, and the API on :8080."

require wisekiosk-src.inc

# scarthgap unpacks file:// SRC_URI into WORKDIR; go.bbclass redirects only the git entry.
SRC_URI += "file://wisekiosk.service"

GO_IMPORT = "github.com/WisewareOrg/WiseKiosk"

LIC_FILES_CHKSUM = "file://src/${GO_IMPORT}/LICENSE;md5=ff8f37ef1b2dd140232b20d67501377f"

# The go module is the backend/ subtree of the checkout.
GO_WORKDIR = "${GO_IMPORT}/backend"
GO_INSTALL = "${GO_IMPORT}/backend/cmd"

inherit go-mod

# The app's modules, each checked against its go.sum.
do_compile[network] = "1"
# Never a Go other than the recipe's, which a go.mod asking for a newer one would download.
export GOTOOLCHAIN = "local"

# Generates internal/boundary/boundary.gen.go with oapi-codegen (the app's go:generate directive)
# before go_do_compile. ${GO} is go-cross's wrapper, which forces the target GOOS/GOARCH, so this
# calls the unwrapped host go it execs.
do_compile() {
    ( cd ${S}/src/${GO_WORKDIR}/internal/boundary && GOOS=${BUILD_GOOS} GOARCH=${BUILD_GOARCH} \
        GOFLAGS=-modcacherw \
        ${STAGING_LIBDIR_NATIVE}/${TARGET_SYS}/go/bin/go \
        tool oapi-codegen -config ../../oapi-codegen.yaml ../../../boundary/openapi.yaml )
    [ -s ${S}/src/${GO_WORKDIR}/internal/boundary/boundary.gen.go ] \
        || bbfatal "oapi-codegen produced no internal/boundary/boundary.gen.go"
    go_do_compile
}

CGO_ENABLED = "0"

# Without cgo Go refuses poky's -linkshared default (GO_DYNLINK:arm and GO_DYNLINK:aarch64 ?= "1") and,
# on arm, go.bbclass's -buildmode=pie; the pie removal applies on every arch, so every board builds the
# backend alike. The GO_DYNLINK suffixes are required; an override-suffixed value wins over the bare name.
GO_DYNLINK:arm = ""
GO_DYNLINK:aarch64 = ""
GOBUILDFLAGS:remove = "-buildmode=pie"

inherit systemd

SYSTEMD_SERVICE:${PN} = "wisekiosk.service"
SYSTEMD_AUTO_ENABLE = "enable"

# `go install ./cmd` names the binary after its directory.
do_install:append() {
    mv ${D}${bindir}/cmd ${D}${bindir}/wisekiosk

    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${WORKDIR}/wisekiosk.service ${D}${systemd_system_unitdir}/wisekiosk.service
}

FILES:${PN} += "${systemd_system_unitdir}/wisekiosk.service"

# TLS anchors for the app's upstream calls.
RDEPENDS:${PN} += "ca-certificates"

# The service account, uid and gid pinned at 10001 because /data is shared by both slots.
# The group is created explicitly; useradd otherwise assigns its own gid.
inherit useradd

USERADD_PACKAGES = "${PN}"
GROUPADD_PARAM:${PN} = "-g 10001 kiosk"
USERADD_PARAM:${PN} = "-u 10001 -g kiosk -d /srv/kiosk -s /bin/false -r kiosk"
