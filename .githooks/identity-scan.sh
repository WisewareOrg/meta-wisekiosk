#!/bin/sh
# The identity scan: gitleaks with .githooks/identity.toml over a copy of the index, refusing on any
# finding. Usage: identity-scan.sh [KNOWN]  KNOWN: a file of known-value [[rules]], added to the patterns.
set -eu

if ! command -v gitleaks > /dev/null 2>&1; then
    echo "identity-scan: gitleaks is not on PATH, so the identity scan cannot run" >&2
    exit 1
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
index="$work/index"
git checkout-index --all --prefix="$index/"

# gitleaks resolves an [extend] path from its working directory, which is the copy, so the known
# values extend the staged patterns, not the working tree's.
config=.githooks/identity.toml
if [ $# -gt 0 ]; then
    # An [extend] rule with a base rule's id replaces that rule, so a known value may not name one.
    sed -n 's/^id = "\(.*\)"$/\1/p' "$index/.githooks/identity.toml" > "$work/ids"
    if [ ! -s "$work/ids" ]; then
        echo "identity-scan: no pattern ids found in .githooks/identity.toml, so the id check cannot run" >&2
        exit 1
    fi
    if clash=$(grep -oFf "$work/ids" "$1"); then
        echo "identity-scan: $1 names the pattern id $clash, which replaces the pattern of that id; rename it" >&2
        exit 1
    fi
    config="$work/identity.toml"
    { printf '[extend]\npath = ".githooks/identity.toml"\n'; cat "$1"; } > "$config"
fi

# gitleaks obeys a .gitleaksignore only at the root of the directory it scans; below it, the file is
# scanned. mktemp names the directory, so no staged path can be the one overwritten.
if [ -e "$index/.gitleaksignore" ] || [ -L "$index/.gitleaksignore" ]; then
    held=$(mktemp -d "$index/.gitleaksignore.XXXXXX")
    mv "$index/.gitleaksignore" "$held/"
fi

cd "$index"
gitleaks dir . --config "$config" --ignore-gitleaks-allow --no-banner --redact --log-level error \
    --report-path - --report-format template --report-template .githooks/identity-report.tmpl
