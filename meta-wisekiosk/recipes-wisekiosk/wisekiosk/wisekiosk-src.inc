# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "bfde3cfb5087f5fac79e128b262d63f81b3f2bb5"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
