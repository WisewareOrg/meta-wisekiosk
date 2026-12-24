"""The shipped kiosk-wifi-reload script reloads brcmfmac until `wlan0` is back, and exits non-zero when it is not.

It runs as its unit runs it, with `modprobe` and `udevadm` mocked on an otherwise empty `PATH` and its sysfs paths
under a scratch root.
"""

import re
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

SCRIPT = Path(__file__).parent / "files/kiosk-wifi-reload"
_ATTEMPTS_LINE = re.search(r"^ATTEMPTS=(\d+)$", SCRIPT.read_text(), re.MULTILINE)
assert _ATTEMPTS_LINE, f"{SCRIPT} has no ATTEMPTS= line"
ATTEMPTS = int(_ATTEMPTS_LINE[1])
SYSFS_PATHS = re.compile(r"(?<![\w./-])(/sys/class/net/wlan0|/sys/module/brcmfmac)")


class Run(NamedTuple):
    """What the script did.

    Attributes:
        exit_code: its exit status.
        calls: the mocked tools' calls, one word each, in order.
        log: its output.
    """

    exit_code: int
    calls: list[str]
    log: str


class TestKioskWifiReload:
    """kiosk-wifi-reload, run as its unit runs it, with the kernel and udev mocked and nothing else on PATH."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Place the script under `tmp_path` with the driver loaded, as after the real fault, and the tools mocked.

        The vendor module holds brcmfmac on both boards, so the `modprobe` mock refuses an unload without
        `--remove-holders`, and with it removes the module and still exits 1, as kmod 31 does. A load of a module
        that is already present exits 0 and does nothing (modprobe(8): "Normally, modprobe will succeed (and do
        nothing) if told to insert a module which is already present").

        Args:
            tmp_path: the scratch board root.
        """
        self.root = tmp_path
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        module = tmp_path / "sys/module/brcmfmac"
        module.mkdir(parents=True)
        wlan0 = tmp_path / "sys/class/net/wlan0"
        probed = tmp_path / "probed"
        self.wlan0_returns = tmp_path / "wlan0-returns"
        calls = tmp_path / "calls"
        self.script = tmp_path / "kiosk-wifi-reload"
        self.script.write_text(SYSFS_PATHS.sub(lambda m: f"{tmp_path}{m.group(1)}", SCRIPT.read_text()))
        mocks = {
            "modprobe": f"""
case " $* " in
*" -r "*)
    echo unload >> "{calls}"
    case " $* " in *" --remove-holders "*) ;; *) exit 1 ;; esac
    rm -rf "{module}"
    exit 1 ;;
esac
echo load >> "{calls}"
[ -e "{module}" ] && exit 0
mkdir -p "{module}"
touch "{probed}"
""",
            "udevadm": f"""
echo wait >> "{calls}"
rm "{probed}" 2>/dev/null || exit 1
[ -e "{self.wlan0_returns}" ] || exit 1
mkdir -p "{wlan0}"
""",
        }
        for tool, body in mocks.items():
            mock = self.bin / tool
            mock.write_text(f"#!/bin/sh\nPATH=/usr/bin:/bin\n{body}")
            mock.chmod(0o755)

    def reload(self) -> Run:
        """Run the script once and read what it did.

        Returns:
            What the script did.
        """
        run = subprocess.run(
            ["/bin/sh", str(self.script)],
            env={"PATH": str(self.bin)},
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        calls = self.root / "calls"
        return Run(run.returncode, calls.read_text().splitlines() if calls.exists() else [], run.stdout + run.stderr)

    @pytest.mark.parametrize(
        ("comes_back", "reloads"),
        [
            pytest.param(True, 1, id="wlan0-back"),
            pytest.param(False, ATTEMPTS, id="wlan0-never-back"),
        ],
    )
    def test_the_reload_brings_wlan0_back_or_fails(self, comes_back: bool, reloads: int) -> None:
        """Reloads get past the vendor module that holds brcmfmac; after `ATTEMPTS` that fail, the script fails.

        Args:
            comes_back: whether a load that probes the driver brings `wlan0` back.
            reloads: how many reloads, each an unload, a load and a wait, the script must have made.
        """
        if comes_back:
            self.wlan0_returns.touch()

        run = self.reload()

        assert (run.exit_code == 0) == comes_back, (
            f"exited {run.exit_code}; want 0 exactly when wlan0 came back ({comes_back})\n{run.log}"
        )
        assert run.calls == ["unload", "load", "wait"] * reloads, (
            f"made {run.calls}; want {reloads} reloads, each unload, load, wait\n{run.log}"
        )
