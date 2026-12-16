"""Unit test for jobs.py: a recipe's job count comes from the build host's real cores and memory.

Each host is a constructed `/proc` and `/sys` tree under a temporary root, so the count is checked for
host shapes no CI runner has: hyperthreaded cores, an affinity mask, cgroup limits on the build's own
cgroup or an ancestor.
"""

import importlib
import importlib.util
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

import pytest

GIB = 1 << 30
JOB = 2 * GIB
PACKAGE = Path(__file__).parent


def _load_jobs() -> ModuleType:
    """Load `jobs.py` beside this file, by path, so no `sys.path` entry is added.

    Returns:
        The `jobs` module.
    """
    spec = importlib.util.spec_from_file_location("jobs", PACKAGE / "jobs.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


jobs = _load_jobs()


def _smt(cores: int) -> dict[int, str]:
    """Return the topology of `cores` hyperthreaded cores numbered the Linux way: CPU n and n + cores share one.

    Args:
        cores: The number of real cores.

    Returns:
        Each CPU's `core_cpus_list`.
    """
    return {cpu: f"{cpu % cores},{cpu % cores + cores}" for cpu in range(2 * cores)}


@dataclass
class Host:
    """A build host as `host_jobs` reads it: topology, memory, the build's cgroup and the limits set on it.

    Attributes:
        siblings: Each CPU's `core_cpus_list`.
        ram: `MemTotal`, in bytes.
        swap: `SwapTotal`, in bytes.
        cpus: The CPUs the build may use; None for every CPU in `siblings`.
        cgroup: The build's cgroup, as `/proc/self/cgroup` names it.
        limits: The files to write in each cgroup directory, by cgroup path.
        meminfo: `/proc/meminfo`'s text in place of one built from `ram` and `swap`.
        membership: `/proc/self/cgroup`'s text in place of one naming `cgroup`.
    """

    siblings: dict[int, str]
    ram: int
    swap: int
    cpus: set[int] | None = None
    cgroup: str = "/"
    limits: dict[str, dict[str, str]] = field(default_factory=dict)
    meminfo: str | None = None
    membership: str | None = None

    def write(self, root: Path) -> None:
        """Write this host's `/proc` and `/sys` under `root`.

        Args:
            root: The directory standing for `/`.
        """
        for cpu, shared in self.siblings.items():
            topology = root / f"sys/devices/system/cpu/cpu{cpu}/topology"
            topology.mkdir(parents=True)
            (topology / "core_cpus_list").write_text(shared + "\n")
        (root / "proc/self").mkdir(parents=True)
        membership = f"0::{self.cgroup}\n" if self.membership is None else self.membership
        (root / "proc/self/cgroup").write_text(membership)
        meminfo = f"MemTotal: {self.ram // 1024} kB\nSwapTotal: {self.swap // 1024} kB\nHugePages_Total: 0\n"
        (root / "proc/meminfo").write_text(meminfo if self.meminfo is None else self.meminfo)
        for path, files in self.limits.items():
            cgroup = root / "sys/fs/cgroup" / path.lstrip("/")
            cgroup.mkdir(parents=True, exist_ok=True)
            for name, value in files.items():
                (cgroup / name).write_text(value + "\n")

    def jobs(self, root: Path) -> int:
        """Return `host_jobs` for this host, written under `root`, with jobs of `JOB` bytes.

        Args:
            root: The directory standing for `/`.

        Returns:
            The job count.
        """
        self.write(root)
        cpus = set(self.siblings) if self.cpus is None else self.cpus
        return jobs.host_jobs(JOB, cpus=cpus, root=root)


CASES = {
    "one job per real core when memory holds more": (Host(_smt(8), ram=32 * GIB, swap=0), 8),
    "memory below the cores bounds the count": (Host(_smt(8), ram=12 * GIB, swap=2 * GIB), 7),
    "swap counts towards memory": (Host(_smt(8), ram=8 * GIB, swap=4 * GIB), 6),
    "only cores in the affinity mask count": (
        Host(_smt(8), ram=64 * GIB, swap=0, cpus={0, 1, 2, 3, 8, 9, 10, 11}),
        4,
    ),
    "a CPU with no topology is its own core": (Host({}, ram=64 * GIB, swap=0, cpus={0, 1, 2}), 3),
    "a range core_cpus_list is one core": (Host({0: "0-1", 1: "0-1"}, ram=64 * GIB, swap=0), 1),
    "a list core_cpus_list is one core": (Host({0: "0,1", 1: "0,1"}, ram=64 * GIB, swap=0), 1),
    "a multi-part core_cpus_list is one core": (
        Host({cpu: "0-1,8-9" for cpu in (0, 1, 8, 9)}, ram=64 * GIB, swap=0),
        1,
    ),
    "memory.max below the host's RAM bounds it": (
        Host(_smt(16), ram=64 * GIB, swap=0, cgroup="/build", limits={"/build": {"memory.max": str(6 * GIB)}}),
        3,
    ),
    # With no caps this host runs 40 jobs; with the two caps applied the other way round, 9.
    "memory.max above the host's RAM leaves it, memory.swap.max caps swap": (
        Host(
            _smt(48),
            ram=64 * GIB,
            swap=16 * GIB,
            cgroup="/build",
            limits={"/build": {"memory.max": str(100 * GIB), "memory.swap.max": str(2 * GIB)}},
        ),
        33,
    ),
    "a limit on an ancestor cgroup bounds the build": (
        Host(
            _smt(16),
            ram=64 * GIB,
            swap=0,
            cgroup="/user.slice/session.scope",
            limits={"/user.slice": {"memory.max": str(8 * GIB)}, "/user.slice/session.scope": {"memory.max": "max"}},
        ),
        4,
    ),
    "limits reading max leave the host's memory and cores": (
        Host(
            _smt(8),
            ram=12 * GIB,
            swap=2 * GIB,
            cgroup="/build",
            limits={"/build": {"memory.max": "max", "memory.swap.max": "max", "cpu.max": "max 100000"}},
        ),
        7,
    ),
    "a CPU quota on an ancestor cgroup bounds the cores": (
        Host(
            _smt(16),
            ram=64 * GIB,
            swap=0,
            cgroup="/docker/build",
            limits={"/docker": {"cpu.max": "200000 100000"}, "/docker/build": {"cpu.max": "max 100000"}},
        ),
        2,
    ),
    "a host without cgroup v2 applies no cgroup limit": (
        Host(
            _smt(8),
            ram=64 * GIB,
            swap=0,
            membership="1:memory:/build\n",
            limits={"/": {"memory.max": str(2 * GIB), "cpu.max": "100000 100000"}},
        ),
        8,
    ),
    "a CPU quota bounds the cores": (
        Host(_smt(16), ram=64 * GIB, swap=0, cgroup="/build", limits={"/build": {"cpu.max": "400000 100000"}}),
        4,
    ),
    "a fractional CPU quota rounds up": (
        Host(_smt(16), ram=64 * GIB, swap=0, cgroup="/build", limits={"/build": {"cpu.max": "250000 100000"}}),
        3,
    ),
    "a memory.max of zero still runs one job": (
        Host(_smt(8), ram=64 * GIB, swap=0, cgroup="/build", limits={"/build": {"memory.max": "0"}}),
        1,
    ),
    "less memory than one job still runs one": (Host(_smt(4), ram=GIB, swap=0), 1),
}


@pytest.mark.parametrize(("host", "expected"), CASES.values(), ids=CASES.keys())
def test_host_jobs(tmp_path: Path, host: Host, expected: int) -> None:
    """Each constructed host gets the job count its cores, memory and cgroup limits allow.

    Args:
        tmp_path: The directory standing for `/`.
        host: The host to construct.
        expected: Its job count.
    """
    counted = host.jobs(tmp_path)
    assert counted == expected, f"{host} ran {counted} jobs"


def test_this_process_affinity_is_the_default(tmp_path: Path) -> None:
    """Without `cpus`, the count is one job per CPU this process may run on, on a host with no topology.

    Args:
        tmp_path: The directory standing for `/`.
    """
    Host({}, ram=1024 * GIB, swap=0).write(tmp_path)
    allowed = len(os.sched_getaffinity(0))
    assert jobs.host_jobs(GIB, root=tmp_path) == allowed, f"expected one job per CPU of {allowed}"


@pytest.mark.parametrize(
    ("limits", "meminfo", "error"),
    [
        ({"/": {"memory.max": "lots"}}, None, ValueError),
        ({"/": {"cpu.max": "400000"}}, None, ValueError),
        ({}, "SwapTotal: 0 kB\n", KeyError),
    ],
    ids=["an unreadable cgroup limit", "a malformed cpu.max", "a meminfo without MemTotal"],
)
def test_an_unreadable_host_fails_the_parse(
    tmp_path: Path, limits: dict[str, dict[str, str]], meminfo: str | None, error: type[Exception]
) -> None:
    """A host whose limits or memory cannot be read raises, so bitbake's parse fails rather than guessing a count.

    Args:
        tmp_path: The directory standing for `/`.
        limits: The cgroup files to write.
        meminfo: `/proc/meminfo`'s text, or None for a well-formed one.
        error: The exception the read raises.
    """
    host = Host(_smt(4), ram=64 * GIB, swap=0, limits=limits, meminfo=meminfo)
    with pytest.raises(error):
        host.jobs(tmp_path)


def test_bitbake_imports_the_package(monkeypatch: pytest.MonkeyPatch) -> None:
    """The package loads as `addpylib` loads it, and every module `BBIMPORTS` names exposes its functions.

    Args:
        monkeypatch: Restores `sys.modules` afterwards.
    """
    spec = importlib.util.spec_from_file_location(
        "wisekiosk", PACKAGE / "__init__.py", submodule_search_locations=[str(PACKAGE)]
    )
    assert spec is not None
    assert spec.loader is not None
    package = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "wisekiosk", package)
    spec.loader.exec_module(package)
    imported = {name: importlib.import_module(f"wisekiosk.{name}") for name in package.BBIMPORTS}
    assert callable(imported["jobs"].host_jobs), "wisekiosk.jobs exposes no host_jobs"
