# wisekiosk

This layer's Python for bitbake. `conf/layer.conf` adds this directory with `addpylib`, so inline
Python in any of the layer's configuration calls it as `wisekiosk.<module>.<function>`. Nothing here
reaches the image.

- `jobs.py`: `host_jobs(ram_per_job)`, the job count for a recipe whose every job adds `ram_per_job`
  bytes at its peak, from the cores and memory of the host bitbake runs on.

## How it fits

- `includes/kiosk.yaml` calls `host_jobs` for WebKit's `PARALLEL_MAKE`. The rule it computes, and what
  every other recipe runs: [`docs/image.md`](../../../docs/image.md) §"How many jobs a build runs".
- `jobs_test.py` beside it checks the count against constructed hosts and that the package loads as
  `addpylib` loads it. `tests/prechecks/test_build_inputs.py` evaluates `includes/kiosk.yaml`'s
  expression against it.

Part of [the image](../../../docs/image.md).

## Knobs

- WebKit's per-job memory: `WEBKIT_RAM_PER_JOB` in `includes/kiosk.yaml`.
