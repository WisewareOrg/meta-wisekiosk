# shellcheck shell=bash
# Test library for the bats files that run bash cases: sourced by `load`, never run.
#
# use_pinned_bash PIN_FILE fails the setup unless both the shell running the case and the `bash` the case starts by
# name are the conda bash that PIN_FILE (mise.toml) pins: `"conda:bash" = "<X.Y>"`. Each is identified by its own
# banner, never by PATH order: BASH_VERSION starts with `<X.Y>.` and the machine type, BASH_VERSINFO[5], carries
# `-conda-` (conda-forge's `<arch>-conda-linux-gnu`; a distribution's reports `<arch>-pc-linux-gnu`). A pin that
# cannot be read fails the setup; there is no fallback.
#
# Residual: a bash that is not a conda build cannot pass; a different conda bash of the same version would, and
# mise.lock's sha256 pins the one build.

use_pinned_bash() {
  local pin_file=$1 pin banner child
  pin=$(sed -n 's/^"conda:bash" = "\(.*\)"$/\1/p' "$pin_file" 2>/dev/null) || pin=
  if [[ -z $pin ]]; then
    echo "cannot read the bash pin from $pin_file" >&2
    return 1
  fi
  banner="$BASH_VERSION ${BASH_VERSINFO[5]}"
  if ! _is_pinned_bash "$pin" "$BASH_VERSION" "${BASH_VERSINFO[5]}"; then
    echo "the shell running the case is not the pinned bash $pin: $banner; run mise install" >&2
    return 1
  fi
  child=$(bash -c 'printf "%s %s" "$BASH_VERSION" "${BASH_VERSINFO[5]}"' 2>/dev/null) || child=
  # shellcheck disable=SC2086 # the banner is two words by construction; anything else is refused below
  set -- $child
  if [[ $# -ne 2 ]] || ! _is_pinned_bash "$pin" "$1" "$2"; then
    echo "the bash the cases start is not the pinned bash $pin: ${child:-no banner}; run mise install" >&2
    return 1
  fi
}

_is_pinned_bash() {
  case $2 in
    "$1".*) ;;
    *) return 1 ;;
  esac
  case $3 in
    *-conda-*) ;;
    *) return 1 ;;
  esac
}
