"""The installed kiosk-seed-config finds the default config the app's recipe installed."""

import subprocess
from pathlib import Path

import pytest


class TestSeedConfig:
    """The seed script and the recipe that installs the default are in different files; the image joins them."""

    @pytest.fixture(autouse=True)
    def setup(self, rootfs: Path) -> None:
        """Keep the unpacked image and name the paths the test measures.

        Args:
            rootfs: the unpacked root filesystem of the built image.
        """
        self.rootfs = rootfs
        self.script = rootfs / "usr/bin/kiosk-seed-config"
        self.seeded = rootfs / "data/config/config.json"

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
