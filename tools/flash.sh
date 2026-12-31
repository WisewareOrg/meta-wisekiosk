#!/usr/bin/env bash
# Writes the card image Jenkins built from a commit. docs/device.md, "Configuring a card", gives its settings.
#
#   tools/flash.sh <machine> <commit> <device>     from the repository root, as `just flash` runs it
set -euo pipefail

readonly MACHINE=${1:?usage: flash.sh <machine> <commit> <device>}
readonly COMMIT=${2:?usage: flash.sh <machine> <commit> <device>}
readonly DEVICE=${3:?usage: flash.sh <machine> <commit> <device>}
readonly IMAGE=$MACHINE-$COMMIT.wic
readonly CARD=build/card
# curl fills in {{JENKINS_LOGIN}} from the environment itself, so the login is on no command line.
readonly CURL=(curl --fail --show-error --variable %JENKINS_LOGIN --expand-user '{{JENKINS_LOGIN}}')
readonly SUDO=(sudo ${SUDO_ASKPASS:+-A})

# The newest run that kept this image, among the folder's jobs and the merge queue's one job per entry.
builds='builds[url,artifacts[fileName]]'
run=$("${CURL[@]}" --silent --get "${JENKINS_FOLDER_URL:?}/api/xml" \
  --data-urlencode "tree=jobs[$builds,jobs[$builds]]" \
  --data-urlencode "xpath=(//build[artifact/fileName='$IMAGE.bz2'])[1]/url/text()" \
  --data-urlencode "wrapper=run")
run=${run#<run>}
run=${run%</run>}
if [[ $run == "<run/>" ]]; then
  echo "Jenkins has no $MACHINE card image of commit $COMMIT" >&2
  exit 1
fi

rm -rf "$CARD"
"${CURL[@]}" --fail-early --create-dirs --output-dir "$CARD" --remote-name \
  "${run}artifact/build/out/$IMAGE.{bz2,bmap}"

echo "Writing $IMAGE to:"
lsblk --nodeps --output PATH,SIZE,MODEL "$DEVICE"
"${SUDO[@]}" .venv/bin/python -B -m bmaptool copy --removable-device "$CARD/$IMAGE.bz2" "$DEVICE"

# bmaptool skips the blocks the image leaves empty. The gap before the first partition is one of them, and holds the
# slot settings of the card's last use (meta-wisekiosk/recipes-bsp/u-boot/README.md, "The backup sector").
first=$("${SUDO[@]}" partx --raw --noheadings --nr 1 --output START "$DEVICE")
"${SUDO[@]}" dd if=/dev/zero of="$DEVICE" bs=512 seek=1 count=$((first - 1)) conv=fsync status=none
