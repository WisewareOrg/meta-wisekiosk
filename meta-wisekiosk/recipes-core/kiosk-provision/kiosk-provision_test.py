"""The shipped kiosk-provision script copies each network settings file with the Windows editor's marks removed."""

import importlib.util
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = Path(__file__).parent / "files/kiosk-provision"
SITE_FILES = sorted(p.name for p in (ROOT / "meta-wisekiosk/recipes-bsp/bootfiles/files/kiosk-config").iterdir())
# The lookbehind keeps `/data/etc/` from being rewritten a second time as `/etc/`.
BOARD_PATHS = re.compile(r"(?<![\w./-])(/boot/config|/run/kiosk|/etc/|/data)")


def _load_rewrite_or_fail() -> Callable[..., Path]:
    """Load `rewrite_or_fail` from the prechecks' shipped-script helper, by path, so no `sys.path` entry is added.

    Returns:
        The helper's `rewrite_or_fail` function.
    """
    path = ROOT / "tests" / "prechecks" / "shipped_script.py"
    spec = importlib.util.spec_from_file_location("shipped_script", path)
    assert spec is not None and spec.loader is not None, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.rewrite_or_fail


rewrite_or_fail = _load_rewrite_or_fail()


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
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin/hostname").symlink_to("/bin/true")
        self.script = rewrite_or_fail(SCRIPT, tmp_path, BOARD_PATHS, tools=("hostname",))

    def provision(self) -> dict[str, bytes]:
        """Run the script once.

        Returns:
            Each site file's copy in `run/kiosk`.
        """
        env = {"PATH": f"{self.root / 'bin'}:/usr/bin:/bin", "LC_ALL": "C"}
        subprocess.run(["sh", str(self.script)], env=env, check=True, capture_output=True)
        return {name: (self.root / "run/kiosk" / name).read_bytes() for name in SITE_FILES}

    @pytest.mark.parametrize(
        ("saved", "expected"),
        [
            pytest.param(b"\xef\xbb\xbfa=NAME\r\nb=2\r\n", b"a=NAME\nb=2\n", id="bom-and-crlf"),
            pytest.param(b"\xef\xbb\xbfa=NAME\nb=2\n", b"a=NAME\nb=2\n", id="bom-and-lf"),
            pytest.param(b"a=NAME\r\nb=2\r", b"a=NAME\nb=2", id="crlf-last-line-ends-in-cr"),
            pytest.param(b"a=NAME\nb=\xef\xbb\xbf2\rx\n", b"a=NAME\nb=\xef\xbb\xbf2\rx\n", id="clean-file-left-as-is"),
            pytest.param(
                b"a=\xef\xbb\xbfNAME\n\xef\xbb\xbfb=2\rx\n",
                b"a=\xef\xbb\xbfNAME\n\xef\xbb\xbfb=2\rx\n",
                id="marks-after-the-start-left-as-is",
            ),
        ],
    )
    def test_the_copy_is_the_source_cleaned(self, saved: bytes, expected: bytes) -> None:
        """A copy that keeps the leading mark or a line-end CR is misread by the network readers.

        Args:
            saved: the bytes the editor saved, `NAME` standing for the file's own name.
            expected: the bytes the readers must be given, likewise.
        """
        for name in SITE_FILES:
            (self.root / "boot/config" / name).write_bytes(saved.replace(b"NAME", name.encode()))

        copies = self.provision()

        wrong = {name: copy for name, copy in copies.items() if copy != expected.replace(b"NAME", name.encode())}
        assert wrong == {}, f"copies differ from {expected!r}: {wrong}"
