# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "addb514510faa990fbb7f672cfa85df2fc0300f0"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
