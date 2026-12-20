# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=task_677-camping_implementation"
SRCREV = "a704fdedc4da8814a8f65b6db24ff39ef84a8545"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
