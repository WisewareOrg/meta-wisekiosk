# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "f36a09bd5d0b14de6759a508b8e9d698d3b32104"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
