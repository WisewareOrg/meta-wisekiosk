# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "df74834e2668b829fd96887fcd9836ba25ee653b"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
