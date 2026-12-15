# wisekiosk

This layer's Python for bitbake. `conf/layer.conf` adds this directory with `addpylib`, so inline
Python in any of the layer's configuration calls it as `wisekiosk.<module>.<function>`. Nothing here
reaches the image.

- `jobs.py`: `host_jobs(ram_per_job)`, the job count for a recipe whose every job may need
  `ram_per_job` bytes at its peak. It is one per real core the build may use, fewer when RAM and swap
  cannot hold `ram_per_job` for each, never fewer than one. Cores are counted within the process's CPU
  affinity, from each CPU's `core_cpus_list`; RAM and swap are `/proc/meminfo`'s, capped by the
  cgroup v2 `memory.max` and `memory.swap.max` the build runs under.

## How it fits

- `includes/kiosk.yaml` calls `host_jobs` for WebKit's `PARALLEL_MAKE`. How every recipe's count is
  set: [`docs/image.md`](../../../docs/image.md) §"How many jobs a build runs".
- `jobs_test.py` beside it checks the count against constructed hosts: hyperthreaded cores, an
  affinity mask, a container memory cap.

Part of [the image](../../../docs/image.md).

## Knobs

- WebKit's per-job memory: `WEBKIT_RAM_PER_JOB` in `includes/kiosk.yaml`.
