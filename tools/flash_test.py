"""The flash tool exits 2 with the usage for a wrong argument count and refuses a device whose sysfs removable is 0.

The device is a file reported as a block device, and sysfs is a scratch directory; nothing is written to a device.
The image arguments name files that do not exist, so a tool that checked them first names the missing image
instead of the device, and the case fails.
"""

import os
import stat
from pathlib import Path

import flash
import pytest


def test_three_arguments_exit_two_with_the_usage(capsys: pytest.CaptureFixture[str]) -> None:
    """A usage error is exit 2 and the usage on standard error.

    Args:
        capsys: Captures the output.
    """
    code = flash.main(["dev", "a", "b"])

    assert code == 2
    assert "usage" in capsys.readouterr().err


def test_a_device_whose_sysfs_removable_is_zero_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The refusal comes before the image is looked at, and names the device.

    Args:
        tmp_path: The scratch directory.
        monkeypatch: Reports the device as a block device and points sysfs at the scratch directory.
        capsys: Captures the output.
    """
    device = tmp_path / "sdz"
    device.write_bytes(b"")
    (tmp_path / "sys" / "sdz").mkdir(parents=True)
    (tmp_path / "sys" / "sdz" / "removable").write_text("0\n")
    real_stat = os.stat

    def stat_of(path: str, *, dir_fd: int | None = None, follow_symlinks: bool = True) -> os.stat_result:
        """Report the device as a block device and anything else as it is.

        Args:
            path: The path.
            dir_fd: Passed on.
            follow_symlinks: Passed on.

        Returns:
            The status.
        """
        found = real_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        return os.stat_result((stat.S_IFBLK | 0o660, *found[1:])) if str(path) == str(device) else found

    monkeypatch.setattr(os, "stat", stat_of)
    monkeypatch.setattr(flash, "SYSFS_BLOCK", tmp_path / "sys")

    code = flash.main([str(device), str(tmp_path / "no.wic.bz2"), str(tmp_path / "no.ext4"), str(tmp_path / "no.pem")])

    assert code == 1
    assert "is not a removable device" in capsys.readouterr().err
