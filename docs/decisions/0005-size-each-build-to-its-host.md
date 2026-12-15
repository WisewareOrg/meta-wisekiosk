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
controls cannot reach its compile jobs. One heavy WebKit job needs about 2.25 GiB at its peak, so on a
small host memory, not cores, bounds how many run. The measurements are in the pull request for
#519 each build host's build uses its own capacity.

## Decision

1. **No tracked file sets a task or job count.** Every recipe but WebKit takes poky's own per-CPU
   defaults for `BB_NUMBER_THREADS` and `PARALLEL_MAKE`, which bitbake computes on each host when it
   parses. Bitbake's memory-pressure check, `BB_PRESSURE_MAX_MEMORY`, holds back new tasks when memory
   stalls.
2. **WebKit's job count is computed from the host: one job per real core, fewer when RAM and swap
   cannot hold the per-job peak for each.** The tree states the code's cost, `WEBKIT_RAM_PER_JOB`; the
   host supplies the cores and memory. Both are read within the build's CPU affinity and cgroup
   memory limits, so a build in a container is sized to the container.

## Alternatives considered

**Keep a fixed count in the tree, sized for the smallest host.** Rejected: it throttles every larger
host. On the larger of the two hosts measured, WebKit's compile at the old fixed count left most of
the CPU unused.

**Set each host's count in its environment or a host-local file, with no default computed.**
Rejected as the primary mechanism: every new host would need tuning by hand before its first good
build. Poky's defaults and kas's pass-through of `BB_NUMBER_THREADS` and `PARALLEL_MAKE` remain as the
override for a host that needs one.

**Size WebKit by memory alone: one job per `WEBKIT_RAM_PER_JOB` of physical RAM.** Rejected: on the
measured host it gave fewer jobs than run well. Idle resident memory moves to swap without stalling the
compile, so swap counts towards the memory term.

**Size WebKit by every logical CPU, as poky's default does.** Rejected: past one job per real core,
hyperthreads added at most a quarter more compile throughput on the measured host, while every
extra WebKit job adds up to 2.25 GiB of memory.

**Make WebKit's jobs cost less memory, by compiling smaller unified-source bundles.** Rejected: one
WebCore source file alone reached the bundle's peak, and compiling the bundle's files separately took
2.4 times the CPU time.

**Limit WebKit's jobs by load or memory pressure while they run** (`ninja -l`, a jobserver).
Rejected: ninja's load limit knows nothing of memory, and bitbake offers no jobserver to share one
budget across tasks.

## Consequences

- A new or larger build host is sized by the same rule with no edit to the tree.
- On a host whose CPU the old fixed count already kept busy, poky's defaults buy nothing for the
  recipes before WebKit: the measured gain in a whole build is WebKit's.
- `WEBKIT_RAM_PER_JOB` is a property of WebKit's code and is remeasured when a WebKit bump changes
  what its heaviest job needs.
- Each host's build parallelism varies with its hardware, so build time does too. Task hashes do not:
  `PARALLEL_MAKE` is outside them, so no host's count costs sstate.
- A build host's swap counts towards WebKit's memory, so a host whose resident memory is busy, rather
  than idle, can stall where the rule allows a job.
