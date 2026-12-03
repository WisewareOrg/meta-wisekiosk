"""The installed kiosk-seed-config finds the default config the app's recipe installed."""

import shutil
import subprocess
from pathlib import Path

import pytest


class TestSeedConfig:
    """The seed script and the recipe that installs the default are in different files; the image joins them."""

    @pytest.fixture(autouse=True)
    def setup(self, rootfs: Path, tmp_path: Path) -> None:
        """Copy the script and the shipped default into a root of its own and name the paths the test measures.

        Args:
            rootfs: the unpacked root filesystem of the built image, read-only.
            tmp_path: where the test's own root lives.
        """
        self.rootfs = tmp_path / "root"
        for relative in ("usr/bin/kiosk-seed-config", "usr/share/wisekiosk"):
            source = rootfs / relative
            if source.exists():
                target = self.rootfs / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if source.is_dir():
                    shutil.copytree(source, target)
                else:
                    shutil.copy2(source, target)
        self.script = self.rootfs / "usr/bin/kiosk-seed-config"
        self.seeded = self.rootfs / "data/config/config.json"

    def run_seed_script(self) -> subprocess.CompletedProcess:
        """Run the installed script with the image unpacked as its root.

        Returns:
            The completed process.
        """
        return subprocess.run(
            ["sh", str(self.script)],
            env={"PATH": "/usr/bin:/bin", "ROOT": str(self.rootfs)},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_installed_script_seeds_a_config_from_the_installed_default(self) -> None:
        """A path the recipe installs and the script reads that differ leaves a board with no config.json."""
        assert self.script.is_file(), "the image does not ship /usr/bin/kiosk-seed-config"
        assert not self.seeded.exists(), "the unpacked image already holds a config.json"

        run = self.run_seed_script()

        assert run.returncode == 0, f"kiosk-seed-config exited {run.returncode}: {run.stdout}{run.stderr}"
        assert self.seeded.is_file(), f"no config.json was seeded; the script said: {run.stdout.strip()}"
        assert self.seeded.stat().st_size > 0, "the seeded config.json is empty"
