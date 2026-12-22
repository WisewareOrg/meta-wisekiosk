"""The shipped kiosk-wifi-reload script brings back a WiFi chip that failed at boot, or restarts the board."""

import re
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
from repo_tree import ROOT
from shipped_script import rewrite

SCRIPT = ROOT / "meta-wisekiosk/recipes-core/kiosk-netcheck/files/kiosk-wifi-reload"
BOARD_PATHS = re.compile(r"(?<![\w./-])(?:/sys/class/net/wlan0|/sys/module/brcmfmac)")


def knob(name: str) -> int:
    """Read a knob from the script, which holds its one definition (the kiosk-netcheck README, §Knobs).

    Args:
        name: the knob's variable.

    Returns:
        Its value.
    """
    values = re.findall(rf"^{name}=(\d+)$", SCRIPT.read_text(), re.MULTILINE)
    assert len(values) == 1, f"the script sets {name} to a number {len(values)} times, not once: {values}"
    return int(values[0])


ATTEMPTS = knob("ATTEMPTS")


class Run(NamedTuple):
    """What the script did.

    Attributes:
        exit_code: its exit status.
        unloads: the `modprobe -r` calls.
        loads: the other `modprobe` calls.
        waits: the `udevadm wait` calls.
        systemctl: each `systemctl` call's arguments, sorted.
        log: its output.
    """

    exit_code: int
    unloads: int
    loads: int
    waits: int
    systemctl: list[list[str]]
    log: str


class TestKioskWifiReload:
    """kiosk-wifi-reload, run as its unit runs it, with the kernel, udev and systemd mocked and nothing else on `PATH`."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Place the script under `tmp_path` with the driver loaded, as it is after the real fault, and the tools mocked.

        The vendor module holds brcmfmac on both boards, so the `modprobe` mock refuses an unload without
        `--remove-holders`.

        Args:
            tmp_path: the scratch board root.
        """
        self.root = tmp_path
        self.script, left = rewrite(SCRIPT, tmp_path, BOARD_PATHS, tools=("modprobe", "udevadm", "systemctl"))
        assert not left, f"the script names board paths or tools the rewrite does not move: {left}"
        self.calls = tmp_path / "calls"
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.module = tmp_path / "sys/module/brcmfmac"
        self.module.mkdir(parents=True)
        wlan0 = tmp_path / "sys/class/net/wlan0"
        probed = tmp_path / "probed"
        comes_back = tmp_path / "comes-back"
        # kmod 31 exits 1 from an unload with --remove-holders that removed the module (the X1 record, both boards)
        mocks = {
            "modprobe": f"""
case " $* " in
*" -r "*)
    case " $* " in *" --remove-holders "*) ;; *) exit 1 ;; esac
    rm -rf "{self.module}"
    exit 1 ;;
esac
[ -e "{self.module}" ] && exit 0
mkdir -p "{self.module}"
touch "{probed}"
""",
            "udevadm": f"""
[ "$1" = wait ] || exit 1
rm "{probed}" 2>/dev/null || exit 1
[ -e "{comes_back}" ] || exit 1
mkdir -p "{wlan0}"
""",
            "systemctl": "",
        }
        for tool, body in mocks.items():
            mock = self.bin / tool
            mock.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{self.calls}"\nPATH=/usr/bin:/bin\n{body}')
            mock.chmod(0o755)
        self.comes_back = comes_back

    def reload(self, comes_back: bool) -> Run:
        """Run the script once and read what it did.

        Args:
            comes_back: whether a load that probes the driver brings `wlan0` back.

        Returns:
            What the script did.
        """
        if comes_back:
            self.comes_back.touch()
        run = subprocess.run(
            ["/bin/sh", str(self.script)], env={"PATH": str(self.bin)}, capture_output=True, text=True, check=False
        )
        calls = self.calls.read_text().splitlines() if self.calls.exists() else []
        modprobe = [call.split()[1:] for call in calls if call.startswith("modprobe ")]
        return Run(
            exit_code=run.returncode,
            unloads=sum("-r" in args for args in modprobe),
            loads=sum("-r" not in args for args in modprobe),
            waits=sum(call.startswith("udevadm wait") for call in calls),
            systemctl=[sorted(call.split()[1:]) for call in calls if call.startswith("systemctl ")],
            log=run.stdout + run.stderr,
        )

    @pytest.mark.parametrize(
        ("comes_back", "reloads", "systemctl"),
        [
            pytest.param(True, 1, [], id="back-past-the-vendor-module"),
            pytest.param(False, ATTEMPTS, [["--no-block", "reboot"]], id="reloads-fail"),
        ],
    )
    def test_the_reload_brings_wlan0_back_or_restarts(
        self, comes_back: bool, reloads: int, systemctl: list[list[str]]
    ) -> None:
        """Reloads get past the vendor module that holds brcmfmac; after `ATTEMPTS` that fail, one non-blocking reboot.

        Args:
            comes_back: whether a load that probes the driver brings `wlan0` back.
            reloads: how many unloads, loads and waits the script must have made.
            systemctl: each `systemctl` call the script must have made, its arguments sorted.
        """
        run = self.reload(comes_back)

        assert run.exit_code == 0, f"exited {run.exit_code}; both outcomes exit 0\n{run.log}"
        assert run.unloads == reloads, f"unloaded {run.unloads} times, want {reloads}\n{run.log}"
        assert run.loads == reloads, f"loaded {run.loads} times, want {reloads}\n{run.log}"
        assert run.waits == reloads, f"waited for wlan0 {run.waits} times, want {reloads}\n{run.log}"
        assert run.systemctl == systemctl, f"asked systemctl {run.systemctl}, want {systemctl}\n{run.log}"
