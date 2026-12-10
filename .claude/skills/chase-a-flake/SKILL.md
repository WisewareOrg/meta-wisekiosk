---
name: chase-a-flake
description: >-
  Run down a check that fails only sometimes, on the bench or in the merge queue: tally its outcomes
  from the bench records before theorising, read each failure's own output for what it rules out,
  reproduce it under the conditions it failed in rather than the check alone, reproduce it offline
  from captured state before spending board time, build a probe faster than the transient and judged
  on the real signal, and, for a performance regression, localise it by diffing what ships and then
  profile instead of bisecting further. Invoke when a check fails intermittently, when a merge-queue
  entry keeps being knocked out by a check its change does not touch, when re-running "to see if it
  passes" is tempting, or when a reproduction loop has run for an hour without one failure.
---

# Chase a flake

A check that fails one run in five has a cause, and every re-run that passes hides it a little
longer. This skill is the order to work in. It sits beside [measure-first](../measure-first/SKILL.md),
which makes one observation trustworthy; this one decides which observations to make.

## 1. Count before theorising

Tally every outcome the bench records hold for the check, before forming a theory. Each record is
`~/.local/state/wisebench/boards/<board>/records/<ts>/`; the check's outcome and message are in
`target_suite/report.jsonl`, and the first line of `bench.log` says whether the run was the queue's
or a hand run. Separate the runs by kind and by what ran before the check.

- **Rate:** failures over runs, per kind of run.
- **Clustering:** failures bunched in one window point at a condition of that window, not at chance.
  Fifteen passes in a row at a one-in-five rate happen about 3% of the time; a streak like that
  says the conditions changed, not that the fault went away.
- **What changed between the window and now:** journal size, what ran before, the build, the
  network. Write it down; it is the first list of suspects.

Never re-run a failing queue entry to see whether it passes. A pass says nothing about the fault, and
the queue's grant runs out while it waits.

## 2. Read the failure's own output first

Every failure message carries numbers, and the numbers rule theories out before any probe is
written. A check that reported `0 boots for 3 attempts` once and `47 boots for 3 attempts` another
time cannot be a cause that removes one boot at a time. Read all the failures' messages side by
side, and drop every theory one of them contradicts.

## 3. Reproduce under the failing conditions

A failure seen only in full-suite runs is not reproduced by running its one check. The checks before
it leave the board in a state: rebooted, crashed on purpose, soaked for an hour, a journal at its cap.
Run the sequence the failure ran, in its order, through the bench driver:

    uv run --locked bench test --board <board> <ref> -- tests/target_suite -rP

and narrow with `-k` only once a narrower run is shown to fail too. `--skip-build` drops the
candidate bundle, so the update checks and any diagnostic that installs it skip themselves; a run
that skips the check under study proves nothing.

## 4. Reproduce offline before spending board time

A full suite on a board costs an hour or more; the same question asked of captured state costs
minutes. Copy the state the check reads (a journal directory, a page's network recording, a bundle)
off the board once, read-only, and ask the check's own question of it in a container pinned to the
board's version of the tool:

- **A journal:** the boards run systemd 255, so read the copy with `journalctl -D <dir>` in an
  Ubuntu 24.04 container, whose systemd is 255. Read a directory with `-D`, as the board does:
  naming files with `--file` fails outright on one damaged file, where `-D` skips it.
- **A page:** build the app's production bundle, serve it with the backend, and drive it in a
  browser with the JIT off and the CPU throttled (Chromium's `--js-flags=--jitless` and the DevTools
  CPU throttling), which runs script the way the Zero's ARMv6 core does, with no JIT.

If the offline copy cannot fail, the cause is not in the state you copied: it is in the moment the
check read it. Say so, and move the probe to that moment.

## 5. A probe faster than the transient, on the real signal

- **Faster than the fault.** A probe that samples every five seconds cannot see a condition that
  lasts two. Read back to back, in one session that reconnects across reboots, and save the state
  around any read that disagrees with the reads before it.
- **On the real signal, never a proxy.** Count what the check counts. A cheap stand-in can fire with
  nothing wrong: `journalctl -F _BOOT_ID` lists a boot id that is only a leftover data object in an
  archived file, with no entry behind it, so comparing it with `--list-boots` raises false alarms. If
  a cheap trigger is all that is affordable, confirm each firing against the real signal before
  capturing.
- **Capture once per event.** A trigger that fires again on every sample while the condition holds
  fills the host's RAM-backed `/tmp` with copies of one state.
- **A probe beside a run is a look.** It reads and changes nothing, and its finding is a lead. The
  number a fix is judged on is taken as measure-first says: a diagnostic under `tests/diagnostics`,
  run through the bench driver.

## 6. A performance regression: diff what ships, then profile

When a check's figure got worse between two builds:

1. **Bisect only to a build pair,** and stop there. Find the last good and first bad builds, then
   diff what each ships rather than the source: the bench keeps each commit's bundle under
   `~/.local/state/wisebench/images/<sha>/`, and `unsquashfs` and `debugfs -R "rdump <dir> <out>"`
   read a file out of it. Byte-identical CSS beside a JS bundle that grew says the regression is in
   the script runtime, not the app's own source.
2. **Find which updates the slow frames land on.** Record the long frames and the page's DOM changes
   with their times, through the inspector, and line them up. Stalls that all sit on two timers name
   the code to fix.
3. **Split each slow frame** into the page's script and the engine's own style, layout and paint, by
   wrapping `queueMicrotask` (where Svelte flushes) and `requestAnimationFrame` from the inspector.
4. **Profile the script offline,** with jitless, throttled Chromium as in step 4, and read where a
   flush spends its time. Elements torn down and rebuilt on every update (an `{#each}` keyed by a value
   that changes, an `{#if}` that swaps one element for another) are the usual find.

Fix the hot path in the app. Neither pinning the dependency back nor raising the bound is a fix.

## 7. Pin the fix

Prove the fix on the board against the check's own bound, over several windows, beside the bad build's
figures. Then leave a test that fails on regression, shown failing against the old code before it is
trusted: for an element that must be updated in place, mark it from the test, trigger the update, and
assert the mark survives.

## Gotchas

- **The fault's window may have closed.** If the failures cluster and the conditions have since
  changed (a journal vacuumed, a router setting reverted), a passing streak is expected. Recreate the
  window's conditions or keep the probe armed through the queue's own runs; don't call it fixed.
- **Name a theory's disproof before chasing it.** For each suspect, write the observation that would
  rule it out, and look for that first.
- **The board's clock comes up at the image's build date** and jumps forward once time is synced, so a
  journal's boots carry build-date start times. Match boots to runs by their end times.
