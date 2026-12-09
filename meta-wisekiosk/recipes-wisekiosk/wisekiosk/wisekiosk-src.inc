# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "3aeb6e50b435a2af5f6d6aaa4bc48fd90fef21b5"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
