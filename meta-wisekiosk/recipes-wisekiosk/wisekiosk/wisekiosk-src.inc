# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "0d147d295b734d4fb2b0716488518e0088a5c727"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
