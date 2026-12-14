"""Fixtures the host suite's rootfs tests share."""

import json
import shutil
import subprocess
from collections.abc import Callable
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


@pytest.fixture(scope="session")
def read_spdx_recipe() -> Callable[[str], dict]:
    """Give a reader of one recipe's SPDX document from the build's SPDX archive.

    Returns:
        A function taking the recipe's name and returning its parsed `recipe-<name>.spdx.json`.
        A member that is not found makes `tar` exit non-zero and raises `subprocess.CalledProcessError`,
        and two matching members make `json.loads` raise, so a missing document never reads as an empty one.
    """
    archive = just_values.evaluate("spdx-archive")
    assert Path(archive).is_file(), f"no SPDX archive at {archive}; the suite runs after the build"

    def read(recipe: str) -> dict:
        """Read one recipe's SPDX document.

        Args:
            recipe: the recipe's name.

        Returns:
            The parsed `recipe-<recipe>.spdx.json` member of the archive.
        """
        member = subprocess.run(
            ["mise", "exec", "--", "tar", "--zstd", "-xOf", archive, "--wildcards", f"*recipe-{recipe}.spdx.json"],
            stdout=subprocess.PIPE,
            check=True,
        )
        return json.loads(member.stdout)

    return read
