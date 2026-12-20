# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "7620452bab48d56b4a9a0dd44fdbda07482bce71"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
