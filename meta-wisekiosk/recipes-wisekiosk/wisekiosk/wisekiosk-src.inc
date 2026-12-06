# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "8e8cda60a0ff5b9ffad99208808fa4a92b49fb11"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
