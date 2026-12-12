# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "f9f5a7473a59b2ec844909a1820fc9424ec28453"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
