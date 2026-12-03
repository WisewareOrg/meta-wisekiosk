# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "613af743d17a6c56becac7c873334f7ad1e4aa79"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
