#!/usr/bin/env bash
# Fails unless this runs in the build environment its checkout asks for: the image's copy of build-env/, which
# BUILD_ENV_DEFINITION names, is the checkout's own.
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ -z "${BUILD_ENV_DEFINITION:-}" ]]; then
  echo "tools/check-build-env.sh: this is not the build environment; tools/build-env.sh <command> runs one there" >&2
  exit 1
fi

if ! diff -ru "$BUILD_ENV_DEFINITION" build-env >&2; then
  echo "tools/check-build-env.sh: this build environment is not the one the checkout's build-env/ describes;" \
    "a Jenkins agent is redeployed from the commit (docs/testing.md, \"Changing the build environment\")" >&2
  exit 1
fi
