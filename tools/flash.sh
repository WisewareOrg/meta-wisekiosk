#!/usr/bin/env bash
# Writes the card image Jenkins built from a commit. docs/device.md, "Configuring a card", gives its settings.
#
#   tools/flash.sh <machine> <commit> <device>     from the repository root, as `just flash` runs it
set -euo pipefail

if (($# != 3)); then
  echo "usage: flash.sh <machine> <commit> <device>" >&2
  exit 2
fi
readonly MACHINE=$1
readonly COMMIT=$2
readonly DEVICE=$3
readonly IMAGE=$MACHINE-$COMMIT.wic.bz2
readonly CARD=build/card
# curl fills in {{JENKINS_LOGIN}} from the environment itself, so the login is on no command line.
readonly CURL=(curl --fail --show-error --variable %JENKINS_LOGIN --expand-user '{{JENKINS_LOGIN}}')
readonly SUDO=(sudo ${SUDO_ASKPASS:+-A})

# A run that kept this image, among the folder's jobs and the merge queue's one job per entry.
builds='allBuilds[url,artifacts[fileName]]'
run=$("${CURL[@]}" --silent --get "${JENKINS_FOLDER_URL:?}/api/xml" \
  --data-urlencode "tree=jobs[$builds,jobs[$builds]]" \
  --data-urlencode "xpath=(//allBuild[artifact/fileName='$IMAGE'])[1]/url/text()" \
  --data-urlencode "wrapper=run")
run=${run#<run>}
run=${run%</run>}
if [[ $run == "<run/>" ]]; then
  echo "Jenkins has no $MACHINE card image of commit $COMMIT" >&2
  exit 1
fi

rm -rf "$CARD"
"${CURL[@]}" --create-dirs --output-dir "$CARD" --remote-name "${run}artifact/build/out/$IMAGE"

# With no block map, bmaptool exits 0 on a damaged image, having written only part of it.
bzip2 --test "$CARD/$IMAGE"

echo "Writing $IMAGE to:"
lsblk --nodeps --output PATH,SIZE,MODEL "$DEVICE"
"${SUDO[@]}" .venv/bin/python -B -m bmaptool copy --nobmap --removable-device "$CARD/$IMAGE" "$DEVICE"
