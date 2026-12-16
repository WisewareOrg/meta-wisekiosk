"""How many compile jobs one recipe runs on the build host bitbake is on."""

import math
import os
from pathlib import Path


def host_jobs(ram_per_job: int, cpus: set[int] | None = None, root: Path = Path("/")) -> int:
    """Return the job count for a recipe whose every job may add `ram_per_job` bytes at the build's peak.

    The rule is [`docs/image.md`](../../../docs/image.md) §"How many jobs a build runs".

    Args:
        ram_per_job: The memory one job adds, in bytes.
        cpus: The CPUs the build may use; None reads this process's affinity.
        root: The directory standing for `/`, from which `/proc` and `/sys` are read.

    Returns:
        The job count, never fewer than one.
    """
    allowed = os.sched_getaffinity(0) if cpus is None else cpus
    cgroups = _cgroup_chain(root)
    cores = min([_real_cores(allowed, root), *_cpu_quotas(cgroups)])
    meminfo = _meminfo(root)
    ram = min([meminfo["MemTotal"], *_limits(cgroups, "memory.max")])
    swap = min([meminfo["SwapTotal"], *_limits(cgroups, "memory.swap.max")])
    return max(1, min(cores, (ram + swap) // ram_per_job))


def _real_cores(cpus: set[int], root: Path) -> int:
    """Return how many cores the CPUs in `cpus` sit on; a CPU with no topology is its own core.

    Args:
        cpus: The CPUs the build may use.
        root: The directory standing for `/`.

    Returns:
        The number of distinct cores.
    """
    cores = set()
    for cpu in cpus:
        listing = root / f"sys/devices/system/cpu/cpu{cpu}/topology/core_cpus_list"
        cores.add(_cpu_list(listing.read_text()) if listing.exists() else frozenset({cpu}))
    return len(cores)


def _cpu_list(text: str) -> frozenset[int]:
    """Return the CPUs a kernel CPU list such as `0,8` or `0-1,8-9` names.

    Args:
        text: The list as the kernel writes it.

    Returns:
        The CPUs it names.
    """
    named = set()
    for part in text.strip().split(","):
        first, _, last = part.partition("-")
        named.update(range(int(first), int(last or first) + 1))
    return frozenset(named)


def _cgroup_chain(root: Path) -> list[Path]:
    """Return this process's cgroup v2 directory and each of its ancestors; empty without cgroup v2.

    Args:
        root: The directory standing for `/`.

    Returns:
        The directories, innermost first.
    """
    membership = root / "proc/self/cgroup"
    for line in membership.read_text().splitlines() if membership.exists() else []:
        if line.startswith("0::"):
            top = root / "sys/fs/cgroup"
            own = top / line[3:].strip().lstrip("/")
            return [own, *own.parents[: len(own.relative_to(top).parts)]]
    return []


def _limits(cgroups: list[Path], name: str) -> list[int]:
    """Return every byte limit named `name` set in `cgroups`; `max` sets none.

    Args:
        cgroups: The cgroup directories that bound this process.
        name: The limit file, such as `memory.max`.

    Returns:
        The limits, in bytes.
    """
    values = [(cgroup / name).read_text().strip() for cgroup in cgroups if (cgroup / name).exists()]
    return [int(value) for value in values if value != "max"]


def _cpu_quotas(cgroups: list[Path]) -> list[int]:
    """Return the CPUs' worth of time each `cpu.max` in `cgroups` allows, rounded up; `max` sets none.

    Args:
        cgroups: The cgroup directories that bound this process.

    Returns:
        The quotas, in whole CPUs.
    """
    quotas = []
    for cgroup in cgroups:
        if (cgroup / "cpu.max").exists():
            quota, period = (cgroup / "cpu.max").read_text().split()
            if quota != "max":
                quotas.append(math.ceil(int(quota) / int(period)))
    return quotas


def _meminfo(root: Path) -> dict[str, int]:
    """Return `/proc/meminfo`'s fields in kB, converted to bytes.

    Args:
        root: The directory standing for `/`.

    Returns:
        Each such field's value in bytes, by name.
    """
    fields = {}
    for line in (root / "proc/meminfo").read_text().splitlines():
        name, _, value = line.partition(":")
        parts = value.split()
        if len(parts) == 2 and parts[1] == "kB":
            fields[name] = int(parts[0]) * 1024
    return fields
