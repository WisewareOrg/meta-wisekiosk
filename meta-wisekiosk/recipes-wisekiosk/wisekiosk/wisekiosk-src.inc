# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "7cf7b3606e7d5693addc0dd05f4e6615966b4e94"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
