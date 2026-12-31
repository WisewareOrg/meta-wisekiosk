# Departures from the organization's standards

Each rule of the organization's standards (`standards/` in WisewareOrg/.github) that this repository does not
apply, to what, why, and its acceptance. A rule not listed here applies to every file
it names. An entry is "proposed" until it is accepted, and its pull request lists it for review until then.

## SH-5 in `kiosk-slot-hook.sh` and `outage.sh`

- **Rule:** SH-5, error handling (`standards/shell.md`, read at bfdccde): a POSIX `sh` script's first command is
  `set -eu`.
- **Applies to:** `meta-wisekiosk/recipes-core/bundles/files/kiosk-slot-hook.sh` and
  `tests/target_suite/outage.sh`, and no other script. Every other script is held to SH-5.
- **Instead:** the hook's first command is `set -u`; `outage.sh` sets no option. Neither stops on a failed
  command.
- **Why, `kiosk-slot-hook.sh`:** every path exits 0, because a non-zero exit from a RAUC hook aborts the
  install. With `-e`, a failed copy of the machine-id into the new slot would refuse the update; without it, the
  install goes on and the new slot boots with its own machine-id. Whether an update is refused when the
  machine-id cannot be carried over is a product decision, not a coding rule.
- **Why, `outage.sh`:** it pins the network to a BSSID no access point carries, in memory only. With `-e`, any
  failed command after the pin ends the script before its un-pin and its give-up reboot, and the board stays off
  the network until it is power-cycled, since the link the host would repair it over is the one cut.
- **Holder:** the shared checks do not run SH-5, so review alone limits this departure to these two files.
- **Accepted:** proposed in pull request 573 (bring meta-wisekiosk onto the wise-ci entry).
- **Reopen if:** the hook is ruled to fail closed, which then needs a board `rauc install` with `/data/etc`
  unwritable showing the install refused and the booted slot good; or `outage.sh` arms its give-up reboot before
  the cut, so that recovery does not depend on the script running to its end.

## LANG-17 for the Python files whose path names no test word

- **Rule:** LANG-17, test code (`standards/README.md`): a file whose path names no test word is product code, held
  to LANG-5's coverage.
- **Applies to:** the Python files under `.claude`, `docs`, `meta-wisekiosk` and `tools`, which `wise-ci.toml`'s
  `[tests] test-code` names (`tools/rotate.py` and `tools/flash.py`, for example). No other language's files.
- **Instead:** no Python file here is product code; none is measured for coverage.
- **Why:** the image holds no Python. No recipe installs a `.py` file or pulls in `python3`, so every Python file is
  host tooling, build-time BitBake code or a test.
- **Holder:** a Python file a recipe installs is product code and leaves `test-code` in the same change; review
  alone holds that, since no check reads what a recipe installs.
- **Accepted:** proposed in pull request 573 (bring meta-wisekiosk onto the wise-ci entry).
- **Reopen if:** a recipe installs a Python file or pulls in `python3`.

## LANG-3 in the unit tests' Makefile

- **Rule:** LANG-3, toolchain (`standards/README.md`; `standards/cpp.md`'s LANG-3 row): `CC` or `CXX` set in a
  Makefile is a second pin, and fails.
- **Applies to:** `meta-wisekiosk/recipes-core/Makefile`, which sets `CC := g++ -x c` when make's default is in
  force.
- **Instead:** the C sources of the unit tests compile with the pinned `g++` as a C compiler.
- **Why:** the shared C check puts only the pinned `g++` on `PATH` and reads the counts with that toolchain's
  `gcov`, which cannot read another compiler's; no form inside this repository holds LANG-3 at the pin.
- **Holder:** the Makefile line names no version, so it follows the `conda:gxx` pin in `mise.toml`.
- **Accepted:** proposed in pull request 573 (bring meta-wisekiosk onto the wise-ci entry).
- **Reopen if:** the shared checks export the pinned `gcc` and `g++` as `CC` and `CXX`; the line is then deleted.

## CXX-2 and JPL Rule 1 in the recipes' compile

- **Rule:** CXX-2 (`standards/cpp.md`) and JPL Rule 1: the language dialect is stated, C99 for JPL.
- **Applies to:** the `do_compile` of `kiosk-bootprof`, `kiosk-drmgrab` and `kiosk-session`, which state no
  `-std=`; the board's GCC compiles them at its default.
- **Instead:** the unit tests compile the same files at `-std=gnu17`, the board compiler's default.
- **Why:** stating `-std=c99` changes the board's compile, which needs a board build first.
- **Holder:** review alone.
- **Accepted:** proposed in pull request 573 (bring meta-wisekiosk onto the wise-ci entry).
- **Reopen if:** a board build at a stated `-std=` passes; one definition is then read by the recipes and the tests.

## JPL Rule 3 in `kiosk-browser.c`'s wait for vt1 (CodeQL alert 1348)

- **Rule:** JPL Rule 3, a shall: every loop has a statically determinable bound.
- **Applies to:** the loop in `main` that waits for vt1
  (`meta-wisekiosk/recipes-core/kiosk-session/files/kiosk-browser.c`), and no other loop.
- **Instead:** the loop waits, unbounded, until another console releases the display.
- **Why:** no bound leaves a working kiosk's behaviour unchanged: one draws over the console held or restarts the
  browser. Moving the wait onto GLib's main loop changes a valid run (the watchdog pet at the switch back to vt1,
  the pet timing, the 5 s re-read of the switch file), and builds the page in a GLib callback no test here shows
  safe.
- **Holder:** CodeQL's `cpp/fprime/jpl-c/loop-bounds`, whose alert 1348 stays open until it is dismissed.
- **Accepted:** proposed in pull request 573. A shall needs a waiver from reviewers independent of the project
  (JPL D-60411, Conventions) before the alert is dismissed.
- **Reopen if:** the GLib main-loop form is shown on a board with the watchdog's pets unchanged.

## JPL Rule 17 for the shipped C's `main`s and signal handler

- **Rule:** JPL Rule 17, a should: typedefs that state size and signedness in place of the basic types.
- **Applies to:** the `int` returns of `main` in `kiosk-bootprof.c`, `kiosk-drmgrab.c` and `kiosk-browser.c`, and
  `on_signal`'s `int sig` in `kiosk-bootprof.c` (CodeQL alerts 1624, 1618, 1626, 1625), and no other declaration.
- **Instead:** each is spelled `int`.
- **Why:** C11 fixes each type as `int`: `main`'s return (5.1.2.2.1, which lets "a typedef name defined as int"
  spell it) and a signal handler's parameter (7.14.1.1). It does not fix the spelling: `int32_t` is in F´'s allowed
  list and is `int` on glibc, so `int32_t` would close the alerts, but the program would then be valid only because
  the C library chose `int` for `int32_t`, which C11 leaves to it. Each `main` is renamed only in the test build, by
  the exports unit's macro. F´'s exemption for an external API does not reach them: the `main`s return literals, not
  an external call's result, `errno`, a system struct's field or a local holding one; `sig` is used only in
  `(void)sig;`, the shipped file passes `on_signal` to `signal` only as a pointer, and its one call, in the test
  build's exports unit, passes the wrapper's own parameter, which carries no external value, so no argument, call or
  comparison exempts it.
- **Holder:** CodeQL's `cpp/fprime/jpl-c/basic-int-types`; each alert is dismissed "won't fix" with its comment.
- **Accepted:** proposed in pull request 573 (bring meta-wisekiosk onto the wise-ci entry).
- **Reopen if:** the organization's C standard names a sized spelling for `main`'s return and a handler's
  parameter.

## SH-3 in `keyboard.sh` and `kiosk-soak.sh`

- **Rule:** SH-3, when to use shell (`standards/shell.md`): a script of more than 100 lines is rewritten in another
  language.
- **Applies to:** `tests/target_suite/keyboard.sh` (123 lines on `main`), split into `keyboard.sh`,
  `keyboard-wait.sh` and the sourced `keyboard-lib.sh`; and
  `meta-wisekiosk/recipes-core/kiosk-soak/files/kiosk-soak.sh` (107 lines on `main`), split into `kiosk-soak.sh`
  and `kiosk-soak-summary.sh`. No other script.
- **Instead:** each is split into shell scripts within the count, not rewritten in another language.
- **Why:** both run on the board, which has busybox's `sh` and `awk` and no other interpreter; the only other
  language there is C. Each part is one step of the original (a phase wait, the report), so the split follows the
  scripts' own seams.
- **Holder:** the shared checks' line count holds each part within 100 lines; review alone holds that a split is not
  used to keep a script in shell elsewhere.
- **Accepted:** proposed in pull request 573 (bring meta-wisekiosk onto the wise-ci entry).
- **Reopen if:** the image gains an interpreter the scripts could be written in, or a part grows past the count.

## SH-8 in the bats tests of the busybox scripts

- **Rule:** SH-8, tests (`standards/shell.md`, read at bfdccde): a script is tested under the shell it runs in.
- **Applies to:** every `.bats` file that loads `meta-wisekiosk/recipes-core/testing/busybox.sh`
  (`kiosk-netcheck_test.bats`, `kiosk-soak-summary_test.bats`), and no other test.
- **Instead:** the scripts run under busybox.net's 1.35.0 x86_64 musl build of upstream's defconfig. The board runs
  poky's 1.36.1, built from poky's defconfig, its fragments and 31 patches, on glibc. Measured against that config:
  `sleep` is an ash builtin on the board and a command on `PATH` under the pin; the pin carries 203 applets the
  board's config does not (`timeout` and `base64` among them), and `$RANDOM` and fractional `read -t`.
- **Why:** no route through a mise backend gives a busybox built as the board's is. busybox.net's newest x86_64
  binary is 1.35.0; Arch's 1.36.1 runs its applets before `PATH`; mise cannot unpack Alpine's apk; conda and aqua
  carry none. A busybox built from poky's recipe inputs matches the board, and needs a published release to pin.
- **Holder:** review alone: a script that calls an applet or builtin the board lacks, or a test that mocks a
  builtin as a command, passes here. `kiosk-netcheck_test.bats` is such a test: its `sleep` mock, which advances the
  simulated uptime, is never called under the board's shell, where its eight no-LAN cases hang (measured once under
  a busybox built from poky's recipe inputs), so those cases are shown under the pinned busybox only.
- **Accepted:** proposed in pull request 573 (bring meta-wisekiosk onto the wise-ci entry).
- **Reopen if:** a busybox built from poky's recipe inputs is published with a checksum `mise.lock` can hold.

## LANG-12 for the pinned bash

- **Rule:** LANG-12, toolchain updates (`standards/README.md`, read at bfdccde): each toolchain pin is kept at the
  toolchain's latest stable release; shell.md's LANG-3 row makes `bash` that toolchain, at one exact `X.Y.Z`, and
  the pin reads `5.3` because that is conda-forge's whole version string for its one 5.3 build, which `mise.lock`
  fixes exactly (`bash-5.3-hc8f965d_0`, by its sha256).
- **Applies to:** `"conda:bash"` in `mise.toml`, and no other pin.
- **Instead:** bash 5.3 as conda-forge builds it, GNU's 5.3 with none of its official patches (it reports 5.3.0);
  GNU's latest is 5.3 at patch 20.
- **Why:** no route gives a patched bash with a checksum `mise.lock` holds and a release Renovate reads.
  conda-forge's only 5.3 build applies no patch; aqua's registry has no bash; the GitHub release builds stop at
  5.2. A bash built here would meet the version and leave nothing that sees GNU's next patch.
- **Holder:** Renovate's conda lookup, through `renovate.json`'s conda-forge registry rule, unproven: no Renovate
  run has read the rule, since Renovate reads a repository's `renovate.json` from its default branch, and every
  conda lookup before it failed. It is shown once a run lists the conda pins with a resolved version; until then
  nothing sees a later bash.
- **Accepted:** proposed in pull request 573 (bring meta-wisekiosk onto the wise-ci entry).
- **Reopen if:** conda-forge publishes bash at 5.3's latest patch; the entry is deleted with that bump.
