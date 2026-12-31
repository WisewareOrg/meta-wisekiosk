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


class TestFlashRefusals:
    """The refusals that come before any image is read or any device is written."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        """Make a file the tool reads as a block device whose sysfs removable is 0.

        Args:
            tmp_path: The scratch directory.
            monkeypatch: Reports the device as a block device and points sysfs at the scratch directory.
            capsys: Captures the output.
        """
        self.tmp_path = tmp_path
        self.capsys = capsys
        self.device = tmp_path / "sdz"
        self.device.write_bytes(b"")
        (tmp_path / "sys" / "sdz").mkdir(parents=True)
        (tmp_path / "sys" / "sdz" / "removable").write_text("0\n")
        self.real_stat = os.stat
        monkeypatch.setattr(os, "stat", self.stat_of)
        monkeypatch.setattr(flash, "SYSFS_BLOCK", tmp_path / "sys")

    def stat_of(self, path: str, *, dir_fd: int | None = None, follow_symlinks: bool = True) -> os.stat_result:
        """Report the device as a block device and anything else as it is.

        Args:
            path: The path.
            dir_fd: Passed on.
            follow_symlinks: Passed on.

        Returns:
            The status.
        """
        found = self.real_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        return os.stat_result((stat.S_IFBLK | 0o660, *found[1:])) if str(path) == str(self.device) else found

    def test_three_arguments_exit_two_with_the_usage(self) -> None:
        """A usage error is exit 2 and the usage on standard error."""
        code = flash.main(["dev", "a", "b"])

        assert code == 2
        assert "usage" in self.capsys.readouterr().err

    def test_a_device_whose_sysfs_removable_is_zero_is_refused(self) -> None:
        """The refusal comes before the image is looked at, and names the device."""
        code = flash.main(
            [
                str(self.device),
                str(self.tmp_path / "no.wic.bz2"),
                str(self.tmp_path / "no.ext4"),
                str(self.tmp_path / "no.pem"),
            ]
        )

        assert code == 1
        assert "is not a removable device" in self.capsys.readouterr().err

    @pytest.mark.parametrize(
        ("message", "device_exists"),
        [
            pytest.param("is not a removable device", True, id="not_removable"),
            pytest.param("Device not found or not a block device", False, id="missing"),
        ],
    )
    def test_the_root_step_refuses_a_device_before_writing(self, message: str, device_exists: bool) -> None:
        """The step that runs as root checks the device itself, and writes nothing to a device it refuses.

        Args:
            message: The refusal the step prints.
            device_exists: Whether the device is still there when root reaches it, or was pulled during the prompt.
        """
        if not device_exists:
            self.device.unlink()

        code = flash.main([flash.WRITE_AND_VERIFY, str(self.tmp_path / "no.wic.bz2"), str(self.device)])

        assert code == 1
        assert message in self.capsys.readouterr().err
        assert (self.device.read_bytes() if self.device.exists() else None) == (b"" if device_exists else None)
