"""The shipped kiosk-provision script copies each network settings file with the Windows editor's marks removed."""

import re
import subprocess
from pathlib import Path

import pytest
from repo_tree import ROOT

SCRIPT = ROOT / "meta-wisekiosk/recipes-core/kiosk-provision/files/kiosk-provision"
SITE_FILES = ("wpa_supplicant.conf", "hostname", "resolv.conf", "kiosk.conf")
BOARD_PATHS = re.compile(r"(?<![\w./-])(/boot/config|/run/kiosk|/etc/|/data)")


class TestKioskProvisionCleaning:
    """TST040<!-- Network settings saved by a Windows editor -->: the copies the readers get are cleaned."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Run the shipped script with its board paths under `tmp_path` and the host's name left alone.

        Args:
            tmp_path: the stand-in board root.
        """
        self.root = tmp_path
        (tmp_path / "boot/config").mkdir(parents=True)
        (tmp_path / "etc").mkdir()
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin/hostname").symlink_to("/bin/true")
        script = tmp_path / "kiosk-provision"
        script.write_text(BOARD_PATHS.sub(lambda m: f"{tmp_path}{m.group(1)}", SCRIPT.read_text()))
        self.script = script

    def provision(self) -> dict[str, bytes | None]:
        """Run the script once.

        Returns:
            Each site file's copy in `run/kiosk`, or None where there is none.
        """
        env = {"PATH": f"{self.root / 'bin'}:/usr/bin:/bin", "LC_ALL": "C"}
        subprocess.run(["sh", str(self.script)], env=env, check=True, capture_output=True)
        copies = {name: self.root / "run/kiosk" / name for name in SITE_FILES}
        return {name: path.read_bytes() if path.exists() else None for name, path in copies.items()}

    @pytest.mark.parametrize(
        ("saved", "expected"),
        [
            pytest.param(b"\xef\xbb\xbfa=1\r\nb=2\r\n", b"a=1\nb=2\n", id="bom-and-crlf"),
            pytest.param(b"\xef\xbb\xbfa=1\nb=2\n", b"a=1\nb=2\n", id="bom-and-lf"),
            pytest.param(b"a=1\r\nb=2\r", b"a=1\nb=2", id="crlf-last-line-ends-in-cr"),
            pytest.param(b"a=1\nb=\xef\xbb\xbf2\rx\n", b"a=1\nb=\xef\xbb\xbf2\rx\n", id="clean-file-left-as-is"),
        ],
    )
    def test_the_copy_is_the_source_cleaned(self, saved: bytes, expected: bytes) -> None:
        """A copy that keeps the leading mark or a line-end CR is misread by the network readers.

        Args:
            saved: the bytes the editor saved in every site file.
            expected: the bytes the readers must be given.
        """
        for name in SITE_FILES:
            (self.root / "boot/config" / name).write_bytes(saved)

        copies = self.provision()

        wrong = {name: copy for name, copy in copies.items() if copy != expected}
        assert wrong == {}, f"copies differ from {expected!r}: {wrong}"
