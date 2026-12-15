# 0005 — Size each build to the host it runs on, from the host's own cores and memory

**Status:** accepted
**Decided:** 2026-12-15 (#519 each build host's build uses its own capacity)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-15 — first written (#519 each build host's build uses its own capacity).

## Context

The image is built on hosts of very different size, and each should use what it has. A task and job
count fixed in a tracked file fits one host: it leaves a larger host idle and can run a smaller one
out of memory. A count that fits the smallest host throttles every other.

WPE WebKit's compile dominates a cold build and runs as one bitbake task, so bitbake's task-level
controls cannot reach its compile jobs. Each WebKit compile job adds about 2.25 GiB at the compile's
peak, so on a small host memory, not cores, bounds how many run. The measurements are in PR #520 each
build host sizes its own build.

## Decision

1. **No tracked file sets a task or job count.** Every recipe but WebKit takes poky's own per-CPU
   defaults for `BB_NUMBER_THREADS` and `PARALLEL_MAKE`, which bitbake computes on each host when it
   parses. Bitbake's memory-pressure check, `BB_PRESSURE_MAX_MEMORY`, holds back new tasks when memory
   stalls.
2. **WebKit's job count is computed from the host: one job per real core, fewer when RAM and swap
   cannot hold each job's share.** The tree states the code's cost, `WEBKIT_RAM_PER_JOB`; the host
   supplies the cores and memory, read within the build's own CPU and memory limits.

## Alternatives considered

**Keep a fixed count in the tree, sized for the smallest host.** Rejected: it throttles every larger
host. On an 8-core, 14.4 GiB build host, WebKit's compile at the replaced fixed `-j4` kept a quarter of
the CPU busy, and ran 1.68 times slower than at one job per core.

**Set each host's count in its environment or a host-local file, with no default computed.**
Rejected as the primary mechanism: every new host would need tuning by hand before its first good
build. Poky's defaults stand aside for a host that sets `BB_NUMBER_THREADS` or `PARALLEL_MAKE`, which
kas passes through from the environment. WisewareOrg/WiseBenchManager#148 bench passes run values as
arguments keeps each run's values out of the environment; these are a host's standing settings, not
a run's.

**Size WebKit with its own ninja pools** (`WEBKIT_NINJA_COMPILE_MAX`, `WEBKIT_NINJA_LINK_MAX`).
Rejected: each is a fixed size read from the environment when WebKit configures, so it is a fixed count
by another name, and with no compile pool set ninja already runs `PARALLEL_MAKE` compile jobs.

**Size WebKit by memory alone: one job per `WEBKIT_RAM_PER_JOB` of physical RAM.** Rejected: on the
8-core host it gave 6 jobs where 8 ran 15% faster, its memory stall peaking at 7% and 15% in two runs. Idle
resident memory moves to swap without stalling the compile, so swap counts towards the memory term.

**Size WebKit by every logical CPU, as poky's default does.** Rejected: on the 8-core host,
hyperthreads added at most 23% more compile throughput past one job per real core, while every extra
WebKit job adds its share of memory.

**Make WebKit's jobs cost less memory, by compiling smaller unified-source bundles.** Rejected: one
WebCore source file alone reached the bundle's peak, and compiling the bundle's files separately took
2.4 times the CPU time.

**Limit WebKit's jobs by load or memory pressure while they run** (`ninja -l`, a jobserver).
Rejected: ninja's load limit knows nothing of memory, and bitbake offers no jobserver to share one
budget across tasks.

## Consequences

- A new or larger build host is sized by the same rule with no edit to the tree.
- `WEBKIT_RAM_PER_JOB` is a property of WebKit's code and is remeasured when a WebKit bump changes
  what its heaviest sources need.
- Each host's build parallelism varies with its hardware, so build time does too. Task hashes do not:
  `PARALLEL_MAKE` is outside them, so no host's count costs sstate.
- A build host's swap counts towards WebKit's memory, so a host whose resident memory is busy, rather
  than idle, can stall where the rule allows a job.
- On a host whose CPU the replaced 6 tasks / `-j6` already kept busy, poky's defaults showed no gain
  for the recipes before WebKit: on the 8-core host the whole build's gain was WebKit's, and one run of
  each cannot rule out that phase running up to a tenth slower.
