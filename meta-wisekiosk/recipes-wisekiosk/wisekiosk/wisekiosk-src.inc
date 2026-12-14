# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "182ac1716b3f165cc2c3d439cf7e7999f062d695"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
