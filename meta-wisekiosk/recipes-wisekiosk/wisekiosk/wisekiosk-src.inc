# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "7f2cf26415686e4b12d487fb28bb4c9ca7dfb7ae"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
