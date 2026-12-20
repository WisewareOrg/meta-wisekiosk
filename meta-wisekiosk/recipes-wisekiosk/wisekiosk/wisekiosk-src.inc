# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "f6986ca19e9f01e03d371019ab7f7293b0631ce9"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
