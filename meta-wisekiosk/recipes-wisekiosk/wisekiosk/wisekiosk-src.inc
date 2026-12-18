# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "5514d6b370a28af934cc05f80cd5f735c566b51d"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
