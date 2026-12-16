# 0005 — Size each build's parallelism to its host: CPU count for every recipe, a memory budget for a memory-bound one

**Status:** accepted
**Decided:** 2026-12-15 (#519 each build host's build uses its own capacity)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-15 — first written (#519 each build host's build uses its own capacity).

## Context

The image is built on hosts that differ widely in cores and memory, and each build should use what
its host has. Bitbake parallelizes at two levels: tasks at once (`BB_NUMBER_THREADS`) and jobs inside
each task (`PARALLEL_MAKE`). Most recipes are bound by CPU. WPE WebKit is not: its compile is one task
whose heaviest jobs each need gigabytes, so on a host with less memory than cores, memory bounds how
many of its jobs can run. A count that fits one host leaves a larger host idle or runs a smaller one
out of memory.

The choice was weighed against four criteria:

1. **No host count in the tree.** A new host is sized without a tree edit.
2. **Memory bounds a memory-bound recipe's jobs**, not only CPU.
3. **It reaches jobs inside one task**, where WebKit's compile runs.
4. **It works on the pinned toolchain**: bitbake 2.8 and the ninja poky ships (1.11.1).

## Decision

1. **Every recipe takes the build system's per-host CPU count.** Poky computes `BB_NUMBER_THREADS` and
   `PARALLEL_MAKE` from the CPUs bitbake may use; the tree sets neither. Bitbake's memory-pressure gate,
   `BB_PRESSURE_MAX_MEMORY`, holds back new tasks while memory stalls.
2. **A memory-bound recipe's job count is a memory budget computed on the host:** one job per real
   core, fewer when the host's memory cannot hold the recipe's per-job cost for each. The tree states
   the cost, a property of the recipe's code; the host supplies cores and memory. WebKit is the one
   such recipe.

## Alternatives considered

| Option | Where it is practice | 1 No tree count | 2 Memory | 3 In-task | 4 Toolchain |
|---|---|---|---|---|---|
| Fixed count in the tree | common in layers and makefiles | no | by hand | yes | yes |
| Per-host count set outside the tree | Yocto `site.conf`, Gentoo `make.conf`, Debian `DEB_BUILD_OPTIONS=parallel=` | yes, per host by hand | by hand | yes | yes |
| **CPU-count default** | poky `bitbake.conf`, ninja, Chromium `autoninja` | **yes** | no | yes | **yes** |
| **Memory budget per job** | RPM `%_smp_tasksize_proc` and `%constrain_build -m`, LLVM `LLVM_RAM_PER_COMPILE_JOB`, Gentoo's one job per 2 GiB | **yes** | **yes** | **yes** | **yes** |
| Resource-declaring scheduler | Bazel `--local_resources` | yes | yes | yes | no |
| Load or pressure admission | `make -l`, `ninja -l`, bitbake `BB_PRESSURE_MAX_*`, `BB_LOADFACTOR_MAX` | yes | pressure only | load only | yes |
| Shared jobserver | GNU make; ninja from 1.13 | yes | no | yes | no |
| Build-system job pools | WebKit `WEBKIT_NINJA_COMPILE_MAX`, LLVM `LLVM_PARALLEL_COMPILE_JOBS` | no | by hand | yes | yes |

**Fixed count in the tree.** Rejected: it fits one host, so it fails criterion 1.

**Per-host count set outside the tree, with no computed default.** Rejected as the mechanism: every
new host needs tuning by hand before its first good build. It stays as an override, since kas passes
`BB_NUMBER_THREADS` and `PARALLEL_MAKE` through from the environment and poky's defaults then stand
aside.

**CPU-count default alone.** Chosen for every recipe, rejected for WebKit: it is blind to memory, so on
a host with less memory than WebKit's jobs need per core it runs that host out of memory.

**Memory budget per job.** Chosen for WebKit. It is the shape RPM and LLVM use: the code states what one
job costs, the host's memory divides it, and the CPU count caps it. The CPU term counts real cores, not
logical CPUs: a second compile job on a hyperthread shares its core's execution units, so it adds
little throughput for a whole job's memory.

**Resource-declaring scheduler.** Rejected: it packs each action against declared CPU and memory, which
needs a scheduler that sees every job. Bitbake schedules tasks, not the jobs inside them.

**Load or pressure admission.** Kept as a backstop, rejected as the mechanism. Load limits know nothing
of memory. Bitbake's pressure gates act only on starting a task, so they cannot reach WebKit's jobs
inside its one task, and they react after memory is already contended.

**Shared jobserver.** Rejected: it caps total jobs across tasks without regard to memory, and the
pinned toolchain has none: bitbake serves no jobserver, and poky's ninja predates jobserver support.

**Build-system job pools.** Rejected: each pool is a fixed size read when the build configures, a
fixed count by another name.

## Consequences

- A host of any size is sized by the same rules, with no edit to the tree.
- Build time varies with the host; task hashes do not, since `PARALLEL_MAKE` is outside them.
- The per-job cost belongs to the recipe's code and is remeasured when a version changes what its
  heaviest jobs need.
- The memory budget is an estimate made when bitbake parses. A host whose memory is busy at build time
  can stall where the budget allowed a job; the pressure gate then holds back other tasks only.
- A recipe that becomes memory-bound takes the CPU-count default until it is given a cost of its own.
- A jobserver in bitbake, with a ninja that joins it, would offer one budget across every task and job,
  and reopens this decision.
