"""Fixtures the host suite's rootfs tests share."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOTFS_TARBALL = (
    "build/tmp-raspberrypi0-wifi/deploy/images/raspberrypi0-wifi/core-image-base-raspberrypi0-wifi.rootfs.tar.bz2"
)


@pytest.fixture(scope="session")
def rootfs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Unpack the built image's root filesystem once per session, without its device nodes.

    Tests treat the result as read-only.

    Args:
        tmp_path_factory: where to unpack.

    Returns:
        The unpacked root.
    """
    assert shutil.which("tar") is not None, "tar is not on PATH"
    assert Path(ROOTFS_TARBALL).is_file(), f"no built rootfs at {ROOTFS_TARBALL}; the suite runs after the build"
    root = tmp_path_factory.mktemp("rootfs")
    subprocess.run(["tar", "--exclude=./dev", "-xjf", ROOTFS_TARBALL, "-C", str(root)], check=True)
    return root
