# Unit test for .githooks/identity-scan.sh: the scan refuses identity in what a commit contains, and nothing a
# committed file says can exempt it.
#
#   bats .githooks/identity-scan_test.bats
#
# Runs the SHIPPED script (or the one named by IDENTITY_SCAN_UNDER_TEST) over the index of a throwaway repository that
# holds the shipped patterns, with the real gitleaks. Every identity-shaped value is made up and assembled at run time,
# so this file carries none.

setup() {
  local root
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  shipped=${IDENTITY_SCAN_UNDER_TEST:-$root/.githooks/identity-scan.sh}
  # Git's own variables are dropped: a GIT_DIR or GIT_INDEX_FILE inherited from a hook would point at the real index.
  unset "${!GIT_@}"
  export HOME=$BATS_TEST_TMPDIR GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
  repo=$BATS_TEST_TMPDIR/repo
  mkdir -p "$repo/.githooks"
  cp "$root/.githooks/identity.toml" "$root/.githooks/identity-report.tmpl" "$repo/.githooks/"
  cd "$repo"
  git init -q
  git add .githooks
  address=$(printf '%s.%s.%s.%s' 10 9 8 7)
  known_value=$(printf "%s-%s-%s" lobby kiosk zz)
}

# stage NAME TEXT -- NAME holds TEXT in the working tree and in the index
stage() {
  mkdir -p "$(dirname "$1")"
  printf '%s\n' "$2" >"$1"
  git add -- "$1"
}

# known_rules ID VALUE -- writes known.toml, one rule that matches VALUE
known_rules() {
  printf '[[rules]]\nid = "%s"\ndescription = "known value"\nregex = '"'''"'\\Q%s\\E'"'''"'\n' "$1" "$2" >known.toml
}

@test "a missing gitleaks exits 1 saying so" {
  run env PATH=/nonexistent /bin/sh "$shipped"
  [ "$status" -eq 1 ]
  [[ $output == *"gitleaks is not on PATH"* ]]
}

@test "an index with no identity in it passes" {
  stage notes.txt "nothing to see"
  run sh "$shipped"
  [ "$status" -eq 0 ]
}

@test "an address in the index is refused and reported by file and line" {
  stage notes.txt "$(printf 'first\nssh root@%s' "$address")"
  run sh "$shipped"
  [ "$status" -ne 0 ]
  [[ $output == *"notes.txt:2"* ]]
}

@test "what the commit contains is judged, not the working tree" {
  stage notes.txt "ssh root@$address"
  printf 'fixed\n' >notes.txt
  run sh "$shipped"
  [ "$status" -ne 0 ]
  [[ $output == *"notes.txt:1"* ]]
}

@test "a known value is refused when its file is given, and passes when it is not" {
  stage notes.txt "host $known_value"
  known_rules known-1 "$known_value"
  run sh "$shipped"
  [ "$status" -eq 0 ]
  run sh "$shipped" known.toml
  [ "$status" -ne 0 ]
  [[ $output == *"notes.txt:1"* ]]
}

@test "a known rule that takes a pattern's id is refused" {
  stage notes.txt "nothing to see"
  known_rules identity-private-ipv4 zz-nothing
  run sh "$shipped" known.toml
  [ "$status" -ne 0 ]
  [[ $output == *"replaces the pattern"* ]]
}

@test "patterns whose ids cannot be read refuse the scan that takes a known file" {
  stage notes.txt "nothing to see"
  sed -i "s/^id = \"\(.*\)\"\$/id = '\1'/" .githooks/identity.toml
  git add .githooks/identity.toml
  known_rules known-1 "$known_value"
  run sh "$shipped" known.toml
  [ "$status" -ne 0 ]
  [[ $output == *"no pattern ids found"* ]]
}

@test "a committed .gitleaksignore does not exempt a finding" {
  stage notes.txt "ssh root@$address"
  stage .gitleaksignore "notes.txt:identity-private-ipv4:1"
  run sh "$shipped"
  [ "$status" -ne 0 ]
  [[ $output == *"notes.txt:1"* ]]
}

@test "an allow comment does not exempt its line" {
  stage notes.txt "ssh root@$address # gitleaks:allow"
  run sh "$shipped"
  [ "$status" -ne 0 ]
  [[ $output == *"notes.txt:1"* ]]
}
