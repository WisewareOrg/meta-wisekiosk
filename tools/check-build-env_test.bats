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
  mkdir -p "$checkout/tools" "$checkout/build-env" "$BUILD_ENV_DEFINITION"
  cp "$root/tools/check-build-env.sh" "$checkout/tools/"
  echo "FROM a" >"$checkout/build-env/Dockerfile"
  cp "$checkout/build-env/Dockerfile" "$BUILD_ENV_DEFINITION/"
  load ../meta-wisekiosk/recipes-core/testing/bash.sh
  use_pinned_bash "$root/mise.toml"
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

@test "a changed file is refused, showing the lines that differ" {
  echo "FROM b" >"$checkout/build-env/Dockerfile"
  assert_refuses "FROM b"
  [[ $output == *"FROM a"* ]]
}

@test "a file only the checkout has is refused by name" {
  : >"$checkout/build-env/added"
  assert_refuses added
}

@test "a file only the image has is refused by name" {
  : >"$BUILD_ENV_DEFINITION/removed"
  assert_refuses removed
}

@test "a changed file in a directory is refused, showing the lines that differ" {
  mkdir "$checkout/build-env/files" "$BUILD_ENV_DEFINITION/files"
  echo old >"$BUILD_ENV_DEFINITION/files/setting"
  echo new >"$checkout/build-env/files/setting"
  assert_refuses "+new"
}

@test "a machine that is no build environment is refused, naming the command that starts one" {
  unset BUILD_ENV_DEFINITION
  assert_refuses tools/build-env.sh
}

@test "an image whose definition is missing is refused" {
  rm -r "$BUILD_ENV_DEFINITION"
  assert_refuses "$BUILD_ENV_DEFINITION"
}
