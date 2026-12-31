# Unit test for tools/check-build-env.sh: the build environment it runs in is the one its checkout asks for.
#
#   bats tools/check-build-env_test.bats
#
# Runs the shipped script from a scratch checkout holding its own `build-env/`. The image's copy of the definition is a
# scratch directory BUILD_ENV_DEFINITION names, as the image does.

setup() {
  local root
  root=$(cd "$BATS_TEST_DIRNAME/.." && pwd)
  checkout=$BATS_TEST_TMPDIR/checkout
  export BUILD_ENV_DEFINITION=$BATS_TEST_TMPDIR/image
  mkdir -p "$checkout/tools"
  cp "$root/tools/check-build-env.sh" "$checkout/tools/"
  make_definitions
  load ../meta-wisekiosk/recipes-core/testing/bash.sh
  use_pinned_bash "$root/mise.toml"
}

# make_definitions -- the checkout's build-env/ and the image's copy, identical and nothing else in either
make_definitions() {
  rm -rf "$checkout/build-env" "$BUILD_ENV_DEFINITION"
  mkdir -p "$checkout/build-env" "$BUILD_ENV_DEFINITION"
  echo "FROM a" >"$checkout/build-env/Dockerfile"
  cp "$checkout/build-env/Dockerfile" "$BUILD_ENV_DEFINITION/"
}

# assert_refuses TEXT -- the check, run from outside the checkout, fails and prints TEXT
assert_refuses() {
  cd "$BATS_TEST_TMPDIR"
  run "$checkout/tools/check-build-env.sh"
  [ "$status" -eq 1 ]
  [[ $output == *"$1"* ]]
}

@test "an image built from the checkout's own definition passes" {
  cd "$BATS_TEST_TMPDIR"
  run "$checkout/tools/check-build-env.sh"
  [ "$status" -eq 0 ]
}

mutate_changed_file() { echo "FROM b" >"$checkout/build-env/Dockerfile"; }
mutate_added_file() { : >"$checkout/build-env/added"; }
mutate_removed_file() { : >"$BUILD_ENV_DEFINITION/removed"; }
mutate_nested_change() {
  mkdir "$checkout/build-env/files" "$BUILD_ENV_DEFINITION/files"
  echo old >"$BUILD_ENV_DEFINITION/files/setting"
  echo new >"$checkout/build-env/files/setting"
}

# each row: the mutation of the two copies, then two texts the refusal must show
mutations=(
  "mutate_changed_file|FROM b|FROM a"
  "mutate_added_file|added|added"
  "mutate_removed_file|removed|removed"
  "mutate_nested_change|+new|-old"
)

@test "a changed, added, removed or nested-changed file is refused, naming or showing the difference" {
  local row mutation first second
  for row in "${mutations[@]}"; do
    IFS='|' read -r mutation first second <<<"$row"
    make_definitions
    "$mutation" || return 1
    assert_refuses "$first" || {
      echo "row $mutation"
      return 1
    }
    [[ $output == *"$second"* ]] || {
      echo "row $mutation: output lacks $second"
      return 1
    }
  done
}

@test "a machine that is no build environment is refused, naming the command that starts one" {
  unset BUILD_ENV_DEFINITION
  assert_refuses tools/build-env.sh
}

@test "an image whose definition is missing is refused, without blaming the checkout for a difference" {
  rm -r "$BUILD_ENV_DEFINITION"
  assert_refuses "$BUILD_ENV_DEFINITION"
  [[ $output != *"is not the one the checkout's build-env/ describes"* ]]
}
