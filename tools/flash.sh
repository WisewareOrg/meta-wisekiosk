#!/usr/bin/env bash
# Writes the card image Jenkins built from a commit. docs/device.md, "Configuring a card", gives its settings.
#
#   tools/flash.sh <machine> <commit> <device> [--clean]     from the repository root
#
# `just flash` runs it without --clean, `just flash-clean` with it.
set -euo pipefail

readonly USAGE='usage: flash.sh <machine> <commit> <device> [--clean]'
readonly MACHINE=${1:?$USAGE}
readonly COMMIT=${2:?$USAGE}
readonly DEVICE=${3:?$USAGE}
readonly MODE=${4:-}
if [[ -n $MODE && $MODE != --clean ]]; then
  echo "$USAGE" >&2
  exit 2
fi
readonly IMAGE=$MACHINE-$COMMIT.wic
readonly CARD=build/card
# curl fills in {{JENKINS_LOGIN}} from the environment itself, so the login is on no command line.
readonly CURL=(curl --fail --show-error --variable %JENKINS_LOGIN --expand-user '{{JENKINS_LOGIN}}')
readonly SUDO=(sudo ${SUDO_ASKPASS:+-A})

# A run that kept this image, among the folder's jobs and the merge queue's one job per entry.
builds='allBuilds[url,artifacts[fileName]]'
run=$("${CURL[@]}" --silent --get "${JENKINS_FOLDER_URL:?}/api/xml" \
  --data-urlencode "tree=jobs[$builds,jobs[$builds]]" \
  --data-urlencode "xpath=(//allBuild[artifact/fileName='$IMAGE.bz2'])[1]/url/text()" \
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

# Without the block map bmaptool exits 0 on a damaged image, having written only part of it.
if [[ $MODE == --clean ]]; then
  bzip2 --test "$CARD/$IMAGE.bz2"
fi

echo "Writing $IMAGE to:"
lsblk --nodeps --output PATH,SIZE,MODEL "$DEVICE"
"${SUDO[@]}" .venv/bin/python -B -m bmaptool copy ${MODE:+--nobmap} --removable-device "$CARD/$IMAGE.bz2" "$DEVICE"

# Clears the gap before the first partition: docs/device.md, "Configuring a card".
first=$("${SUDO[@]}" partx --raw --noheadings --nr 1 --output START "$DEVICE")
"${SUDO[@]}" dd if=/dev/zero of="$DEVICE" bs=512 seek=1 count=$((first - 1)) conv=fsync status=none
