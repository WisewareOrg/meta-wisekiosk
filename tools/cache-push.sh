#!/bin/sh
# Uploads what this build added to the shared cache. A site without one skips it, and a failed upload
# is reported and does not fail the run.
[ -n "${BAKERY_SERVER:-}" ] || {
  echo "no cache server set"; exit 0
}
BAKERY_API_KEY=$(cat /bakery-secrets/write-key) bakery sstate push "$BAKERY_ORG" "$BAKERY_PROJECT" "$SSTATE_DIR" \
  || echo "cache upload failed with status $?; the run goes on"
