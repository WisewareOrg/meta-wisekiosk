"""Fixtures the host suite's rootfs tests share."""

import shutil
import subprocess
from pathlib import Path

import just_values
import pytest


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
    tarball = just_values.evaluate("rootfs-tarball")
    assert Path(tarball).is_file(), f"no built rootfs at {tarball}; the suite runs after the build"
    root = tmp_path_factory.mktemp("rootfs")
    subprocess.run(["tar", "--exclude=./dev", "-xjf", tarball, "-C", str(root)], check=True)
    return root
