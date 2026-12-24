# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "2ab43e73d162bbd36bc0befe8295fe7d821f1b96"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
