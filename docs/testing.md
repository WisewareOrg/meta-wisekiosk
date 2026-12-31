# Testing

What proves a change is good enough to ship, at each tier.

| Tier | Guarantees | Runs |
|---|---|---|
| Static (CI; the identity scan also at commit) | The prechecks hold: no identity or Markdown link breaks, every repository-tree row passes (the set is the `Run the prechecks` step of `guards.yml`, every test file in `tests/prechecks/`); the `wise-ci` job passes every [wise-ci](https://github.com/WisewareOrg/wise-ci) check over the tree (its README lists them); every unit test passes (the `python`, `shell` and `cpp` checks of the `wise-ci` job, "Unit tests" below). | Every PR and merge-group commit (CI); the identity scan at every commit (pre-commit hook). |
| Build (`just build`) | The kas config resolves and bitbake completes: an image artifact exists. | On demand, locally, and in Jenkins on every merge-queue entry; the full image build never in the GitHub Actions workflows (§"Changing the build environment" has the one recipe the `build-env` workflow builds). |
| Host (`tests/host_suite`) | Each check passes before any install: the rootfs names the commit the build started from, `systemd-analyze verify`/`systemctl is-enabled`, run against the unpacked rootfs, are clean for every unit this layer's recipes ship, the emergency shell and a start that never finishes each carry the limit that restarts the board, the installed `kiosk-seed-config` seeds a non-empty `config.json` into it, the image carries an executable `kiosk-bootprof`, the build's SBOM names the engine under both NVD products, the kernel's SBOM lists no x86 source, lists assembler sources, and lists a source in every directory the image ships kernel modules from, the built card image's first partition is a FAT that Windows reads, with the site files, and starts after the boot script's backup sector, the built U-Boot contains the Raspberry Pi's watchdog driver, and the build's CVE scan can run ([`security.md`](security.md) §"Measured nothing"). | In Jenkins, on the build agent, after the build; a run started with `BUILD` off skips it. |
| Device smoke (`tests/target_suite`) | The candidate, installed on the board by an image update, passes every active `TST` item whose check is in `tests/target_suite` and not marked `periodic`, except a case marked `needs_driver` on a board whose env file lacks that driver: it is skipped, and the run's record says so (see "Running it"). Each item in the [requirements tree](requirements/README.md) states its own stimulus and pass condition. | Jenkins: one run on each board type per merge-queue entry. |
| Weekly run (`tests/target_suite --periodic`) | The whole suite: the Device smoke row's items and the items marked `periodic` ("Ordering and selection"). | Weekly, on a schedule the site's Jenkins holds, with `PYTEST_ARGS` set to `--periodic` ("Running it"). Its result is the run's record, as for any run. |

A test on a board runs on a real board through the Jenkins pipeline, whose record names the commit and
the board runner it ran on: a recipe that parses is not a recipe that works.

## Running the static checks by hand

`just install-hooks` points `core.hooksPath` at `.githooks`, once per clone. `just check` runs the one
entry, `uv run --locked wise-ci`: every wise-ci check over the tree, as the `wise-ci` workflow job does. Its
tool versions are wise-ci's at the commit the `wise-ci` dev dependency's `rev` in `pyproject.toml` names,
and Renovate bumps that `rev` and the lock together through the `wise-renovate` preset's wise-ci group.
Any other check runs by hand with the command its workflow step gives.

## Unit tests

A unit test is named `<unit>_test.<ext>` and sits beside its unit, so it sorts next to what it tests;
integration tests live in `tests/`. A test that covers several units
sits beside them, in the directory they share. The `python` check of `wise-ci`
finds the Python ones by name, with no list to maintain: pytest runs every tracked `*_test.py`, wherever
they are. A shell test is a bats-core `.bats` file (`tools/kas-run_test.bats`, `tools/kiosk-ssh_test.bats`,
`meta-wisekiosk/recipes-core/kiosk-netcheck/kiosk-netcheck_test.bats`), run by the `wise-ci` shell check, which
runs `bats` over every tracked `.bats` file, so a shell test in a file named otherwise never runs. Adding a unit
test needs no CI edit. Nothing rejects a misplaced one, which runs wherever it is, and a unit test misnamed
`test_*.py` is not run: both rest on review. Every Python unit test is pytest-collectable. A helper that lives under `tests/`
(`tests/just_values.py`, for example) is unit-tested from `tests/prechecks/`, in a file named
`test_<helper>…py`: a `*_test.py` under `tests/` loads `tests/conftest.py`, which the `python` check cannot.
No Python file here is product code, a departure from LANG-17 that `departures.md` states, with its reason and
what reopens it. `wise-ci.toml`'s `[tests] test-code` names the top-level directories holding Python whose path
names no test word. A Python test is written for the behaviour it checks, never for a coverage figure.
A unit test of a shipped script is a Python `<script>_test.py` in its recipe's directory, beside
`files/` (`meta-wisekiosk/recipes-core/kiosk-wifi-reload/kiosk-wifi-reload_test.py`), run by the
`python` check of `wise-ci`. A shell script that stays shell is tested by a `.bats` file beside it
(`meta-wisekiosk/recipes-core/kiosk-netcheck/kiosk-netcheck_test.bats`), run by the `wise-ci` shell check, under
busybox's `sh` and applets, as the board runs it (`meta-wisekiosk/recipes-core/testing/busybox.sh`; the busybox is
pinned in `mise.toml`), at another build, a departure `departures.md` states. The no-LAN cases of
`kiosk-netcheck_test.bats` are shown under the pinned busybox only: their `sleep` mock on `PATH` advances the
simulated uptime, and the board's busybox runs `sleep` as an ash builtin, so under a build of the board's config the
mock is never called and those cases hang. The bats tests, bats itself and the bash scripts they start run under the
bash `mise.toml` pins, found first on `PATH`: mise-action puts it there in CI, and `mise activate` or mise's shims do
so locally. Each bash `.bats` file's `setup` fails every case unless both its own shell and the `bash` its cases
start are that pin (`meta-wisekiosk/recipes-core/testing/bash.sh`).
A unit test of a shipped C file is a GoogleTest `<unit>_test.cpp` in its recipe's directory (GoogleTest is the
framework cpp.md's LANG-9 row reads). The shipped file is C, which a C++ unit cannot include, so a C unit beside it,
`<unit>_test_exports.c`, includes the recipe's own source file whole, so the code under test is the code the image
builds, and gives the test external names for the static functions and state it calls; `<unit>_test_exports.h`
declares them for both sides. Libraries the file calls (libdrm, GLib, WPE WebKit, systemd) are mocks under the
recipe's `mocks/`, and the system calls it makes are redirected by macros before the include to the mocks of
`mocks/<unit>_mock.c`, a separate unit no redirection reaches. A path that ends in `exit` runs in a child process
(`streams::capture_in_child`), which gives the status the child exited with, or the signal that ended it, or neither
where the call returned, and what it wrote to each stream: the case compares the status, its stderr exactly and its
stdout, so the code's own `exit` is observed rather than mocked and a sanitizer's report fails the case even where its
status is the code's own. A failed assertion runs the same way, the case expecting the signal `SIGABRT`, with stderr
matched on the function's name and the assertion's text (`streams::failed_assertion_in`), since glibc's message
carries the file's path and line too; the text is a literal copied from the shipped line, so an assertion reworded
fails its case. GoogleTest's death-test macros are not used, since their expansion holds a `goto` (JPL Rule 11), an
unchecked `fprintf` and `fflush` (Rule 14) and conditions with side effects (Rule 19) in the test's own body. The
suites that fork keep GoogleTest's `DeathTest` suffix, whose suites GoogleTest runs first, so every fork comes before
any later test could start a thread. A path that returns runs in process with both streams captured
(`meta-wisekiosk/recipes-core/testing/streams.hpp`). An `exit` reached in process would end the binary as a pass, so
`check` runs each binary with GoogleTest's `TEST_PREMATURE_EXIT_FILE` and fails when the file is left behind.
`meta-wisekiosk/recipes-core/Makefile` builds and runs the three
(`make -C meta-wisekiosk/recipes-core check`), against GoogleTest from `mise.toml`; `wise-ci.toml`'s `[cpp] test`
names that command, so the `wise-ci` check's `cpp` job runs them under the sanitizers and coverage and holds the
shipped files to 100% of lines and branches.

## Running it

The [`Jenkinsfile`](../Jenkinsfile) builds, checks and tests one board type per branch of its
`parallel` step, in three stages, on two kinds of Jenkins agent:

```mermaid
flowchart LR
  subgraph image["agent yocto"]
    build["Build"] --> host["Host tests"]
  end
  subgraph board["agent board-&lt;machine&gt;"]
    target["Board tests"]
  end
  host --> target
```

Steps on one agent share one turn on it. The steps are in the [`Jenkinsfile`](../Jenkinsfile).

- Every agent is the build environment ([`image.md`](image.md) §"The build environment"), so no step starts a container. A run
  whose agent was built from another `build-env/` than its commit's stops before its first step, printing the difference.
- **Build** and **Host tests** run on an agent labelled `yocto`. Build stashes the bundle and Host tests archive it once they pass, so a bundle that failed them is
  never offered. `tools/cache-push.sh` uploads the build's sstate and downloads to the cache server
  ([`image.md`](image.md) §"The build environment").
- **Board tests** run on an agent labelled `board-<machine>`, which holds that board's labgrid
  `env.yaml` at `/board/env.yaml`. It unstashes the bundle and runs
  `pytest tests/target_suite --lg-env /board/env.yaml --bench-candidate <HEAD> --bench-image <bundle>`
  followed by the run's `PYTEST_ARGS`. Both options come from the `wisebench` pytest plugin in the dev
  dependency group; the candidate is the commit the agent checked out.

Each suite publishes its results as a JUnit record, `records/suite.xml`, in its stage.

A run prints one line, `bench-plan`, before it starts, because Jenkins says nothing of a stage before it
starts. WiseBenchManager's web view of the runs (`souschef`) reads it to show the steps still to come. It is made
from the same list the run is made from:

`bench-plan {"v":2,"lanes":[{"lane":...,"steps":[{"id":...,"kind":...,"label":...,"runs_on":...}]}]}`

- `lane`: the parallel branch's name, here the board type.
- `steps`: in running order; each follows the one before it.
- `id`: the step's name within its lane.
- `kind`: `build` or `test`.
- `label`: what a view calls the step.
- `runs_on`: the label of the agent it needs.

**A merge-queue entry** (a branch named `gh-readonly-queue/…`) runs both board types in parallel, always
with the Build and Host tests steps. Each posts a `bench-pipeline (<machine>)` check on the entry's commit: in progress
while it runs, then `success` or `failure`. On a pull request the `bench-pipeline` workflow
([`.github/workflows/bench-pipeline.yml`](../.github/workflows/bench-pipeline.yml)) posts a passing
`bench-pipeline (<machine>)` check for each board type, so the real result is the one in the queue.

Each agent keeps one tree, `kiosk-tree` under the agent's root, whichever job or queue entry runs: a job's own
workspace would leave a build tree for every queue entry.

One run tests one commit: the newest its first agent found on the branch, which every later lane checks
out; for a queue entry, the entry's commit.

The queue's job takes no parameters, and the `Jenkinsfile` sets its build retention. Every other job
defines its own parameters and retention in the site's Jenkins configuration: the `Jenkinsfile` sets
neither, because its `properties` step would replace the job's parameters.

**A run started by hand** takes these parameters and runs the board types `BENCH_MACHINE` names:

| Parameter | Effect |
|---|---|
| `BENCH_MACHINE` | `raspberrypi0-wifi`, `raspberrypi3-64`, or `all` for both: what is built, and which `board-<machine>` agent tests it. |
| `BUILD` | Off: no Build or Host tests step, no `--bench-candidate` or `--bench-image`, so the target suite tests the board as it is and installs nothing. |
| `PYTEST_ARGS` | Added after `tests/target_suite`: `--periodic`, `--soak`, `-k <name>`. A queue entry passes none. |

`--periodic` adds the tests marked `periodic` ("Ordering and selection"). `--soak` adds a day-long run of
TST014<!-- Memory over a long run --> and does not judge that run's growth bound. The two are independent.

A run's timeout counts the wait for an agent, and a soak holds its board for a day, so a queue entry waiting for that board can time out untested and posts its check as not passed.

A by-hand recipe (`just kiosk-bundle`, `just screenshot`) takes its machine from `BENCH_MACHINE`
([`image.md`](image.md)): for a 3A+, run `BENCH_MACHINE=raspberrypi3-64 just <recipe>`.

The two suites:

- `tests/host_suite` — runs before anything is installed, against the build's own output. One
  test reads the commit the rootfs names, so an image built from another commit
  never reaches the board; another unpacks the rootfs tarball and runs `systemd-analyze verify`
  and `systemctl is-enabled`, both `--root=`-pointed at it, against every unit this layer's recipes
  ship that the build's package manifest lists, so a unit that would strand the board never reaches it either; a third runs the rootfs's
  `kiosk-seed-config` and asserts a `config.json` appears, so an install path and a read path that
  disagree never reach it ([`test_seed_config.py`](../tests/host_suite/test_seed_config.py)).
  Another asserts the image carries the boot profiler
  ([`test_boot_profiler.py`](../tests/host_suite/test_boot_profiler.py)). Another asserts the build's SBOM
  names the engine under both NVD products ([`test_engine_cpes.py`](../tests/host_suite/test_engine_cpes.py)). Another asserts the kernel's SBOM lists
  no x86 source, lists assembler sources, and lists a source in every directory the image ships kernel modules
  from, by directory and not by module ([`test_kernel_spdx.py`](../tests/host_suite/test_kernel_spdx.py)). Another runs the CVE scan of the build
  ([`test_cve_scan.py`](../tests/host_suite/test_cve_scan.py)). Another reads the first partition of the
  built card image with the pinned 7-Zip and asserts it is FAT with the four site files in `config/`
  ([`test_card_image.py`](../tests/host_suite/test_card_image.py)); a second test there asserts that partition
  starts after the sector the boot script keeps its backup in. Another asserts the emergency shell and a start that
  never finishes each carry the limit that restarts the board
  ([`test_units.py`](../tests/host_suite/test_units.py)). Another asserts the built U-Boot contains the Raspberry
  Pi's watchdog driver ([`test_boot_loader.py`](../tests/host_suite/test_boot_loader.py)).
- `tests/target_suite` — one autouse fixture (`conftest.py`) switches on `install_candidate`
  (`tests/conftest.py`'s shared setup, whose docstring gives its steps). It installs the candidate
  through `just kiosk-install` of the candidate's bundle (below) when there is one, and what it found
  before and after is the `Installed` that TST016<!-- Running the image update's build -->,
  TST019<!-- Configuration held across an image update --> and
  TST028<!-- Log kept across an image update --> judge, as `board.updates.installed`. It prints the
  board's meta-wisekiosk commit into the run's own record on every run — so the record carries the
  board's commit even under a `-k`-filtered run where TST016<!-- Running the image update's build -->
  itself would not execute. The commit under test
  comes from the `bench_candidate` fixture, set by `--bench-candidate`, never an environment variable — `None`
  when the run is given none, in which case the setup fixture skips only its install, and the
  tests that judge it skip.
  What a test changes on the board, and how it is undone, is in the docstring of the `tests/board/`
  method that changes it. Apart from an image update's slots, which the test returns to the
  candidate, a change lives in `/run` or `/tmp`, so a real reboot clears any a dead run leaves, and
  `install_candidate` clears the backend's runtime drop-ins and mask at the start of every session. A
  change that persists across reboots is undone as its method's docstring says.
  `Config.boot_without_config` (`tests/board/app/config.py`) sets the board's config aside, with a
  restore script and counter on `/data` and a boot unit in `/etc`, undone at the next boot and again by
  the suite's cleanup. `System.restart_logging_marker` (`tests/board/system/__init__.py`) puts a one-shot unit in
  `/etc` that removes itself in the start it arms, and `System.cleanup_order` hard-links the journal's
  archived files into a snapshot on `/data`; `install_candidate` removes what a dead run left of either.
  A unit a test puts in `/etc` goes through `Unit.install` (`tests/board/unit.py`), which registers its
  removal on the board's cleanup.
  While the keyboard test runs, the panel shows the board's text console.

The `periodic` tests make their test bundles with `tools/kas-run.sh`, so a `--periodic` run needs, on the
agent that runs the suite, the build environment of [`image.md`](image.md) §"The build environment", the checkout's own build tree, and the signing
keys. The refused-update tests' bundles are built under `build/`. The image-update
tests' bundles are built in a directory under the host's `/tmp`: they are signed by the operator key and
carry the fleet's `compatible`, so they are kept there for the run, never in the build tree's deploy output
(issue #252 image update behaviour). They are copies of the image the start-of-run install used, staged in
the run directory and handed to `update_bundles.py`, never one read from a deploy directory.
`update_bundles.py` takes `rauc`, `debugfs` and `e2fsck`, and
`refused_bundles.sh` takes `rauc`, from the native recipes' sysroots, staged by
`bitbake <recipe> -c addto_recipe_sysroot` in the tree they run in. Before installing one, `Updates.allow_test_bundle` confirms the board refuses it
without the run's nonce.

The target suite builds no image: it installs the bundle `--bench-image` names, the `bench_image` fixture, with
`just kiosk-install <board> <bench_image>`, which takes the file as given.

Every install the target suite makes goes through [`tools/kiosk-install.py`](../tools/kiosk-install.py),
so the agent needs what any installing host needs ([`updates.md`](updates.md) §"Delivering an
update"); an install that cannot reach the agent's server fails to fetch the bundle.

A run with `BUILD` off runs the target suite only: no Build or Host tests step, and `bench_candidate` stays
`None`, so it tests a running board without a build and installs nothing.

Every dedicated test on a board is a pytest case under `tests/`, run through the pipeline with
`PYTEST_ARGS` set to `-k <name>` — never an ad hoc script, loop or ssh one-liner. A test
driven outside the pipeline carries none of its provenance, and its result is not evidence for a
review, an investigation or a PR. Outside the pipeline, a board is only inspected: its state is
read, and nothing on it changes.

`tests/diagnostics` is the bank of diagnostics for a running board: each case runs against the board as it is,
without a build, and leaves it as it found it, so any case is safe to run with the rest. `just kiosk-diagnose` runs the whole
bank, and `just kiosk-diagnose -k <name> -rP` one case; the recipe never builds, and leaves the
target suite out. It reaches the board `LG_ENV` describes, `/board/env.yaml` unless set. A session handed a build is refused before any test.

`just kiosk-diagnose -k radio_under_load` reads the board's radio before and after the network load
TST008<!-- Sustained network load --> applies, and records the load's rate, the signal at each edge
and the counters' deltas across the load; it judges nothing. It changes nothing on the board, so it
runs against a running board.

Four diagnostics take TST009<!-- Motion stutter measured -->'s window on the replayed page apart, and
record what they find without judging it: `-k card_frame_stutter` counts the window's stalls with the
park cards' frame as built and with it stripped; `-k frame_cpu_profile` records each process's CPU time
across the window and the page's DOM change count; `-k stall_timeline` records when the page's long
frames fall against when its DOM changes; and `-k update_cost` splits each long frame into the page's
own script and the engine's style, layout and paint. Each puts the board behind the replay and turns the
inspector on for the run, as TST009<!-- Motion stutter measured --> does, and its cleanup undoes both, so each runs
against a running board.

`just kiosk-diagnose -k wifi_crash_restart -rP` crash-restarts the board once and records what its
WiFi chip did at the boots after; what it records is in the module docstring of
`tests/diagnostics/test_wifi_crash_restart.py`.

`tests/applications/screenshot` is the suite of the screenshot application, which runs on the board.
It is separate from the image suite and the diagnostics, and the queue job does not run it.
The tool's own unit test, `meta-wisekiosk/recipes-core/kiosk-drmgrab/kiosk-screenshot_test.py`, on
constructed buffers and no board, runs in CI. A run with `PYTEST_ARGS` set to
`tests/applications/screenshot -k on_board -rP` installs the candidate and runs
`test_on_board.py`; the pipeline always names `tests/target_suite` too, so without the `-k` it runs as well.

The board comes from labgrid's own env file — a target named `main`, a `NetworkService` resource carrying
the board's address, an `SSHDriver` — kept untracked, since this repository is public and the address is
site-specific. On a board runner it is the agent's `/board/env.yaml`, which the Board tests step hands the target
suite with `--lg-env`; a plain `pytest` run points at one with `LG_ENV`. The agent's environment carries
`PIPELINE_KEYS_DIR` for this layer.

The power-cut tests also need an `ExternalPowerDriver` in that file, whose commands run
`uv run --locked --env-file <file> kasa --host <plug> on` and `off` from the checkout, with the
plug's login in a `KEY=value` file outside the tree, passed by `--env-file` and never shell-sourced.
TST047<!-- Power cut that damages the record of which image to start --> also needs `settings_may_be_spoiled: true` under the
target's `options`, which only a board someone can reach should have.
The `python-kasa` git pin in `pyproject.toml` is for that plug's login, and `renovate.json` records
why it is pinned.

The plug's driver block moves from one board's env file to another's only while both boards are idle: an env file is read when a run starts, and a plug that powers a different board than its env file names cuts that board's power.

A board whose env file has no switched plug omits the driver, and its power-cut cases (TST002<!-- Power cut while showing -->, TST003<!-- Power cut during an image update -->, TST012<!-- Cold boot to the panel -->,
TST021<!-- Configuration held across a power cut -->, TST038<!-- Logs of a start after a power cut -->,
TST043<!-- Power cut while starting -->,
TST047<!-- Power cut that damages the record of which image to start --> and the case of TST023<!-- Image that cannot start --> whose
update has no kernel, marked `needs_driver`) are skipped before setup. Each skip is a `skipped` setup line in the
run's JUnit record, with the case's id in its name and the missing driver in its reason.

The suites run in the project's own locked environment, which the pipeline syncs with `uv sync --locked`; what
the test helpers import is in `pyproject.toml`'s `dev` group, `wisebench` among it. `kasa` is not imported:
labgrid runs it as the plug's command.

## Changing the build environment

A pull request that changes `build-env/` finds agents built from the base branch's definition, so its queue entry would stop. Two
steps stand in for that:

1. **On the pull request**, the `build-env` workflow
   ([`.github/workflows/build-env.yml`](../.github/workflows/build-env.yml)) builds both images from the pull request's
   own definition and, in a clone with a throwaway key, builds one small recipe from source by the documented commands.
   It runs only where the environment or the scripts that start it change, and weekly, which finds a source of the image that has gone.
2. **Before it is queued**, the site's agents are redeployed from the pull request's head commit, while no run is in
   progress. The agents' image is built from this repository's `build-env/` at the commit the site names, target `agent`,
   and its tag carries that commit, since Compose keeps an image whose tag it already has. The entry then builds and tests
   in the new environment. Until it merges, any other entry whose commit has the base branch's definition stops; if it is
   abandoned, the agents go back to the base branch's commit.

Renovate proposes the image's updates in one monthly pull request that never merges itself, since each needs that redeploy.

## What no test does

**Nothing is added to the image for testing except inert test tools.** A test works from the host over
ssh with what the image ships; a tool the image lacks is added to it only when it does nothing until a
test runs it, as `evemu-tools` is. Anything else is built outside the image and copied to the board's
`/tmp` at run time.

**A host-side suite never touches the real home directory.** Where its code can write to `~/.ssh`,
`~/.config` or `~/.gitconfig`, an autouse fixture points `HOME` and `XDG_*` at a temporary directory
from its first commit: a seeded failure runs mutated code, and can overwrite the real files.

## Writing a target-suite test

**A test's contract is its item's text.** Each target-suite test checks one `TST` item in
[`docs/requirements/tst/`](requirements/tst/): the stimulus it states, its bound, and its pass, fail
and invalid conditions. Nothing else is part of the contract. A test records `requirement`, the
values its item judges, under the same names as every test of its kind (a recovery records
`back_s`), and what tells its case or its stimulus apart, or explains a failure the judged values
cannot. A check the item does not ask for is not in the test.

**Every test reads arrange, act, assert,** three blocks separated by single blank lines, against
`self.board` and `self.record`. A test method takes only `self` and its parametrized values: before
each test, the autouse `_board_and_record` in `tests/target_suite/conftest.py` puts a new `Board`
and the test's `Record` on the instance. That Board is built with the test's fixture lookup, and
reaches what the run builds on demand through `board.fixture(name)` — the update bundles as
`board.updates.bundles`, the refused offers as `board.updates.refused_offers`, the start-of-run
install as `board.updates.installed`, and the replay proxy that
`@replaying(<recording>)` (`tests/replay/__init__.py`) puts on a test. A board a fixture opens for itself has
no fixture lookup, and `board.fixture` says so. A class holds test methods and, when every test in
it starts from the same board state, a `setup_method`; no class writes `teardown_method`, which
would run after the board's undo. A test whose stimulus must be judged taken before its outcome can
be timed adds one act and assert pair, as TST006<!-- Image update with a new application build -->
judges the update installed and restarted into before it times the panel from that restart. So does
a test with a second stimulus: TST023<!-- Image that cannot start --> and
TST024<!-- Image that cannot reach the network --> judge the fallback before they install a
valid update. So does a test whose second read can be invalid where the first can already show a
breach: TST005<!-- Frozen page recovered --> judges its time before it reads the picture, so that an
invalid read does not hide a late panel.

**Tests that differ only in stimulus and bound are one parametrized test.** Each row is
`case(<TST id>, <values>…)`, which makes the item's id the case's id and its first value. A
fault-to-back test's row is the item, its fault, the read that says the thing is back, and its
bound: the fault returns the host instant its time counts from, mapped from the board's own record
where only the board knows it, and `board.seconds_until(<read>, since=…)` times from it. Where a row's run can show which of two
stimuli it met, every fault in that table also returns the record's properties that tell them apart
(none for the rest), and the test records them before it times. Instants are
the host's `time.monotonic()`, taken on the side of the event that can only overstate a time.

**A stimulus that did not take fails the check as invalid, from inside the stimulus.** A method that
applies a stimulus confirms it took and raises through `invalid_if(<how it did not take>)`
(`tests/board/part.py`), so the message reads `INVALID CHECK, not an appliance failure: …` and the
test body holds no validity logic of its own. Where the stimulus was applied and only its strength
or the board's starting state is in doubt, a `confirm_…` call ends the assert block instead, so an
observed breach fails first: TST008<!-- Sustained network load -->'s load, the configuration
tests' loss check, and whether a start TST043<!-- Power cut while starting --> cut short could have been marked good. A stimulus that did not take is judged invalid from inside it, before its outcome
is read, and so is one whose invalid condition can itself cause the breach, as a page reload makes
frame stalls. A breach the stimulus itself reveals fails the test from inside it, as an assertion that
is not marked invalid: `Board.restart_with` fails a board that does not come back in a new boot,
which is TST004<!-- Kernel crash -->'s restart by itself, and `Network.cut_off` fails a board that
restarted during the outage. A starting state that makes the stimulus impossible to apply is
confirmed before it instead: TST008<!-- Sustained network load -->'s link, read by
`Network.confirm_link_carries_load`, stops the call as invalid before any load when the board's own
send rate is at or below the floor TST008<!-- Sustained network load --> states (`LINK_FLOOR_MBIT`),
a sign of the link, not the rate the load travels at.

**A test holds what it measured before the stimulus,** in a name that says so, and compares the
after against it.

**The board is a tree of parts** (`tests/board/`). `Board` itself is the connection, the restarts,
the faults on the whole board, the waits, and the way to a run's fixtures; everything else belongs to
a part, a subclass of `Part` that `Board.__init__` builds. Their class docstrings say what each one
holds. A part registers its undos on `board.cleanup` and reaches a sibling only through the board's
public path. A part never holds the record: every method returns what it
measured, and the test records it. A recorded read returns its raw text, with the parse where a
record needs it. A named result type exists only where the value is passed whole, carries methods,
or has neighbouring fields of one type that a reorder could silently swap. `tests/board/` imports
nothing from `tests/target_suite/` at run time.

**Waits for a condition are tenacity polls,** in `Board.seconds_until`, `Board.wait_for` and
`Board.longest_lapse_s`, which take a read that raises one of `Board.ERRORS` as one that does not
hold, and fail the test once the wait gives up. A read a wait polls says "not yet" by returning
False or None, or by raising one of `Board.ERRORS`; an assertion inside it ends the wait at once,
which is right only where the read means it to. A wait whose caller needs what the read saw returns
it: `wait_for` returns the first read that has a value, so no part keeps a read aside for a later
caller.

**Teardown and record order.** For each test, in this order: the autouse fixtures run,
`_board_and_record` builds the Board and the Record, and `device_context` records the device facts;
`setup_method` runs; the test's own fixtures start; the test runs;
`pytest_runtest_teardown` (`tests/target_suite/conftest.py`) closes the Board's cleanup, last first,
while the fixtures are still alive; then the fixtures tear down, each recording what it holds as it
goes.

**Ordering and selection.** `@pytest.mark.sends_update` is the only ordering rule:
`pytest_collection_modifyitems` runs the marked tests after every other, and an install from a test
without the mark fails it. A case marked
`@pytest.mark.soak` is deselected unless the run passes `--soak`, and one marked `@pytest.mark.periodic`, which builds an image or changes the one on the board, unless it passes `--periodic`. No queue entry runs a changed boot file, which reaches a board only by a card flash: before such a change merges, flash the board that has the switched plug and run on it, with `--periodic`, every case that starts the board through the boot files. A case marked `@pytest.mark.needs_driver(<driver>)` is skipped on a board whose env file configures no such driver.
