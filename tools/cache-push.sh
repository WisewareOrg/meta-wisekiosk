#!/bin/sh
# Uploads the sstate and the sources this build added to the shared cache. A site without one skips it, and a failed
# upload is reported and does not fail the run.
[ -n "${BAKERY_SERVER:-}" ] || {
  echo "no cache server set"; exit 0
}

# push KIND DIRECTORY
push() {
  BAKERY_API_KEY=$(cat /bakery-secrets/write-key) bakery "$1" push "$BAKERY_ORG" "$BAKERY_PROJECT" "$2" \
    || echo "$1 upload of $2 failed with status $?; the run goes on"
}

push sstate "$SSTATE_DIR"
# bakery uploads a directory's own files and no directory in it. BitBake asks a mirror for each source by its file
# name alone, whichever directory of DL_DIR holds it.
for directory in "$DL_DIR" "$DL_DIR/npm2" "$DL_DIR"/uninative/*; do
  if [ -d "$directory" ]; then
    push downloads "$directory"
  fi
done
