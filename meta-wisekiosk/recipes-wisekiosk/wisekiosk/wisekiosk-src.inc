# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "3a0f56b2a0fcff7a2d3ec25adadb94cda263f509"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
