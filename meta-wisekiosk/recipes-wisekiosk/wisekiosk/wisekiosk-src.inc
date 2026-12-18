# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=main"
SRCREV = "102db1b488a28789e1babae2d4d3a8f07fee449c"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
