"""Host suite: the built image carries the boot profiler its diagnostic unit runs."""

import stat
from pathlib import Path, PurePosixPath

UNIT = Path(__file__).resolve().parents[1] / "diagnostics" / "kiosk-bootprofile.service"


def test_the_image_carries_the_boot_profiler(rootfs: Path) -> None:
    """The file the `kiosk-bootprof` unit's `ExecStart` names is a regular file the owner can execute.

    Args:
        rootfs: the unpacked root filesystem of the built image.
    """
    exec_lines = [line for line in UNIT.read_text().splitlines() if line.startswith("ExecStart=")]
    assert len(exec_lines) == 1, f"{UNIT.name} has {len(exec_lines)} ExecStart= lines, expected exactly 1"
    exec_path = PurePosixPath(exec_lines[0].removeprefix("ExecStart=").split()[0])
    assert exec_path.is_absolute(), f"{UNIT.name} ExecStart= names {str(exec_path)!r}, expected an absolute path"
    in_image = rootfs / exec_path.relative_to("/")

    if not in_image.exists():
        found = "missing"
    elif not in_image.is_file():
        found = "not a regular file"
    else:
        found = f"mode {stat.filemode(in_image.stat().st_mode)}"

    assert in_image.is_file() and in_image.stat().st_mode & stat.S_IXUSR, (
        f"{exec_path} in the image is {found}, expected a regular file with the owner-execute bit set"
    )
