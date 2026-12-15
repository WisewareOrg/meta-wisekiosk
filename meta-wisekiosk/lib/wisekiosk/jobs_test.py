"""Unit test for jobs.py: a recipe's job count comes from the build host's real cores and memory.

Each host case is a constructed `/proc` and `/sys` tree under a temporary root, so the count is checked
for a host shape no CI runner has: hyperthreaded cores, a CPU affinity mask, a container memory cap.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

GIB = 1 << 30


def _load_jobs() -> ModuleType:
    """Load `jobs.py` beside this file, by path, so no `sys.path` entry is added.

    Returns:
        The `jobs` module.
    """
    spec = importlib.util.spec_from_file_location("jobs", Path(__file__).with_name("jobs.py"))
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


jobs = _load_jobs()


def _host(
    root: Path,
    siblings: dict[int, str],
    mem_total: int,
    swap_total: int,
    memory_max: str | None = None,
    swap_max: str | None = None,
) -> None:
    """Write a host's topology, `/proc/meminfo` and, when given, its cgroup v2 limits under `root`.

    Args:
        root: The directory standing for `/`.
        siblings: Each CPU's `core_cpus_list`, the CPUs that share its core.
        mem_total: `MemTotal` in bytes.
        swap_total: `SwapTotal` in bytes.
        memory_max: The cgroup's `memory.max`, or None for no cgroup file.
        swap_max: The cgroup's `memory.swap.max`, or None for no cgroup file.
    """
    for cpu, shared in siblings.items():
        topology = root / f"sys/devices/system/cpu/cpu{cpu}/topology"
        topology.mkdir(parents=True)
        (topology / "core_cpus_list").write_text(shared + "\n")
    (root / "proc").mkdir()
    (root / "proc/meminfo").write_text(
        f"MemTotal:       {mem_total // 1024} kB\nMemFree:        1024 kB\nSwapTotal:      {swap_total // 1024} kB\n"
    )
    cgroup = root / "sys/fs/cgroup"
    cgroup.mkdir(parents=True)
    if memory_max is not None:
        (cgroup / "memory.max").write_text(memory_max + "\n")
    if swap_max is not None:
        (cgroup / "memory.swap.max").write_text(swap_max + "\n")


def _smt(cores: int) -> dict[int, str]:
    """Return the topology of `cores` hyperthreaded cores numbered the Linux way: CPU n and n + cores share a core.

    Args:
        cores: The number of real cores.

    Returns:
        Each CPU's `core_cpus_list`.
    """
    return {cpu: f"{cpu % cores},{cpu % cores + cores}" for cpu in range(2 * cores)}


def test_one_job_per_real_core_when_memory_holds_them(tmp_path: Path) -> None:
    """Eight hyperthreaded cores with memory for thirteen jobs run eight: a hyperthread is not a core.

    Args:
        tmp_path: The directory standing for `/`.
    """
    _host(tmp_path, _smt(8), mem_total=int(14.4 * GIB), swap_total=16 * GIB)
    assert jobs.host_jobs(int(2.25 * GIB), cpus=set(range(16)), root=tmp_path) == 8


def test_memory_bounds_the_count_below_the_cores(tmp_path: Path) -> None:
    """Eight cores with 12 GiB of RAM and 2 GiB of swap hold six jobs of 2.25 GiB.

    Args:
        tmp_path: The directory standing for `/`.
    """
    _host(tmp_path, _smt(8), mem_total=12 * GIB, swap_total=2 * GIB)
    assert jobs.host_jobs(int(2.25 * GIB), cpus=set(range(16)), root=tmp_path) == 6


def test_only_cores_in_the_affinity_mask_count(tmp_path: Path) -> None:
    """A process allowed CPUs 0-3 and their siblings 8-11 has four cores, however many the host has.

    Args:
        tmp_path: The directory standing for `/`.
    """
    _host(tmp_path, _smt(8), mem_total=64 * GIB, swap_total=0)
    assert jobs.host_jobs(GIB, cpus={0, 1, 2, 3, 8, 9, 10, 11}, root=tmp_path) == 4


def test_a_container_memory_cap_bounds_the_count(tmp_path: Path) -> None:
    """A container capped at 8 GiB of memory and 1 GiB of swap on a 64 GiB host holds four jobs of 2.25 GiB.

    Args:
        tmp_path: The directory standing for `/`.
    """
    _host(
        tmp_path,
        _smt(16),
        mem_total=64 * GIB,
        swap_total=16 * GIB,
        memory_max=str(8 * GIB),
        swap_max=str(1 * GIB),
    )
    assert jobs.host_jobs(int(2.25 * GIB), cpus=set(range(32)), root=tmp_path) == 4


def test_an_unlimited_cgroup_leaves_the_host_memory(tmp_path: Path) -> None:
    """A cgroup whose limits read `max` is bounded by the host's memory alone.

    Args:
        tmp_path: The directory standing for `/`.
    """
    _host(tmp_path, _smt(8), mem_total=12 * GIB, swap_total=2 * GIB, memory_max="max", swap_max="max")
    assert jobs.host_jobs(int(2.25 * GIB), cpus=set(range(16)), root=tmp_path) == 6


def test_a_cpu_without_topology_is_its_own_core(tmp_path: Path) -> None:
    """A host that exposes no core topology counts each allowed CPU as a core.

    Args:
        tmp_path: The directory standing for `/`.
    """
    _host(tmp_path, {}, mem_total=64 * GIB, swap_total=0)
    assert jobs.host_jobs(GIB, cpus={0, 1, 2}, root=tmp_path) == 3


@pytest.mark.parametrize("listing", ["0-1", "0,1"])
def test_both_spellings_of_a_core_cpus_list_name_one_core(tmp_path: Path, listing: str) -> None:
    """`core_cpus_list` writes a sibling pair as a range or a list; either is one core.

    Args:
        tmp_path: The directory standing for `/`.
        listing: The sibling pair as `core_cpus_list` writes it.
    """
    _host(tmp_path, {0: listing, 1: listing}, mem_total=64 * GIB, swap_total=0)
    assert jobs.host_jobs(GIB, cpus={0, 1}, root=tmp_path) == 1


def test_never_fewer_than_one_job(tmp_path: Path) -> None:
    """A host with less memory than one job still runs one.

    Args:
        tmp_path: The directory standing for `/`.
    """
    _host(tmp_path, _smt(4), mem_total=GIB, swap_total=0)
    assert jobs.host_jobs(4 * GIB, cpus=set(range(8)), root=tmp_path) == 1


def test_this_host_gets_at_least_one_job() -> None:
    """On the real host, with its own `/proc` and `/sys`, the count is a positive integer."""
    assert jobs.host_jobs(int(2.25 * GIB)) >= 1
