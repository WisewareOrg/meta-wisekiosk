# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "b7ae23f60fad2d1e629c11cfc46cfe9d7b835ca3"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
