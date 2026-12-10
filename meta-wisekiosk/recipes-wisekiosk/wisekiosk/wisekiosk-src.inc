# The app commit, pinned once; wisekiosk-frontend and wisekiosk-backend both require this file.

HOMEPAGE = "https://github.com/WisewareOrg/WiseKiosk"
LICENSE = "MIT"

SRC_URI = "git://github.com/WisewareOrg/WiseKiosk.git;protocol=https;branch=bug_664-update_in_place"
SRCREV = "f46c24b6417b1e34e7884a3049cea98dd7b3b45d"

# The app carries no release version; `+git` is poky's spelling.
PV = "0.0+git"
