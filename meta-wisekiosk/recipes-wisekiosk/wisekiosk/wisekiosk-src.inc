# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "045c0cd3cd6e2a7f22657a4d8fc252282cc527cf"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
