"""How many compile jobs one recipe runs on the build host bitbake is on.

One job per real core, fewer when the host's memory and swap cannot hold a job's peak for each. Both
are read inside whatever limits the build runs under: the process's CPU affinity and its cgroup v2
memory caps, so a container on a shared host is sized to its own share.
"""

import os
from pathlib import Path


def host_jobs(ram_per_job: int, cpus: set[int] | None = None, root: Path = Path("/")) -> int:
    """Return the job count for a recipe whose every job may need `ram_per_job` bytes at its peak.

    Args:
        ram_per_job: The most memory one job of the recipe needs, in bytes.
        cpus: The CPUs the build may use; None reads this process's affinity.
        root: The directory standing for `/`, from which `/proc` and `/sys` are read.

    Returns:
        The smaller of the real cores and the jobs memory and swap hold, never fewer than one.
    """
    allowed = os.sched_getaffinity(0) if cpus is None else cpus
    cores = _real_cores(allowed, root)
    meminfo = _meminfo(root)
    cgroup = root / "sys/fs/cgroup"
    ram = _capped(meminfo["MemTotal"], cgroup / "memory.max")
    swap = _capped(meminfo["SwapTotal"], cgroup / "memory.swap.max")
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
    """Return the CPUs a kernel CPU list such as `0,8` or `0-1` names.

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


def _meminfo(root: Path) -> dict[str, int]:
    """Return `/proc/meminfo`'s kB fields, in bytes.

    Args:
        root: The directory standing for `/`.

    Returns:
        Each field's value in bytes, by name.
    """
    fields = {}
    for line in (root / "proc/meminfo").read_text().splitlines():
        name, _, value = line.partition(":")
        fields[name] = int(value.split()[0]) * 1024
    return fields


def _capped(host: int, limit: Path) -> int:
    """Return `host` bytes, or the cgroup limit in `limit` when it is set and smaller.

    Args:
        host: The host's own amount, in bytes.
        limit: A cgroup v2 limit file, which reads a byte count or `max`.

    Returns:
        The amount this build may use, in bytes.
    """
    if not limit.exists():
        return host
    value = limit.read_text().strip()
    return host if value == "max" else min(host, int(value))
