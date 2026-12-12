# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "d54aa4cad87120a6a34329fce8960c92c8056946"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
