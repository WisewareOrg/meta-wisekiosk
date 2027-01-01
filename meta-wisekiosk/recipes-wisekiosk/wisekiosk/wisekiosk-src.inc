# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "25d5b9484d2c167c30b18645a46d23188d780db6"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
