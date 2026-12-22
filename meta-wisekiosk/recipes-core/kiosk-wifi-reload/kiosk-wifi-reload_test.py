"""The shipped kiosk-wifi-reload script brings back a WiFi chip that failed at boot, or fails its unit.

The two rows pin the README beside it, §Conventions: the unload gets past the vendor module and is judged by sysfs,
the attempt count holds, the script has no restart path of its own, and it reads nothing outside the three tools.
"""

import importlib.util
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest

SCRIPT = Path(__file__).parent / "files/kiosk-wifi-reload"
BOARD_PATHS = re.compile(r"(?<![\w./-])(?:/sys/class/net/wlan0|/sys/module/brcmfmac)")


def _load_rewrite_or_fail() -> Callable[..., Path]:
    """Load `rewrite_or_fail` from the prechecks' shipped-script helper, by path, so no `sys.path` entry is added.

    Returns:
        The helper's `rewrite_or_fail` function.
    """
    path = Path(__file__).resolve().parents[3] / "tests" / "prechecks" / "shipped_script.py"
    spec = importlib.util.spec_from_file_location("shipped_script", path)
    assert spec is not None and spec.loader is not None, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.rewrite_or_fail


rewrite_or_fail = _load_rewrite_or_fail()


def knob(pattern: str, source: Path = SCRIPT) -> int:
    """Read a number from a shipped file, which holds its one definition (the README beside it, §Knobs, lists the knobs).

    Args:
        pattern: a regular expression for the line, with one group for the value.
        source: the file that holds it.

    Returns:
        Its value.
    """
    values = re.findall(pattern, source.read_text(), re.MULTILINE)
    assert len(values) == 1, f"{source.name} matches {pattern} {len(values)} times, not once: {values}"
    assert values[0].isdigit(), f"{source.name} gives {values[0]!r} where {pattern} wants a bare number"
    return int(values[0])


ATTEMPTS = knob(r"^ATTEMPTS=(\S+)$")
WAIT = knob(r"^WAIT=(\S+)$")
UNLOAD_WAIT_MS = knob(r"^\s*modprobe -r .*--wait=(\S+) ")
TIMEOUT_START_S = knob(r"^TimeoutStartSec\s*=\s*(\S+)$", SCRIPT.with_name("kiosk-wifi-reload.service"))
_TIMEOUT_S = 10


class Run(NamedTuple):
    """What the script did.

    Attributes:
        exit_code: its exit status.
        unloads: the `modprobe -r` calls.
        loads: the other `modprobe` calls.
        waits: the `udevadm wait` calls.
        systemctl: each `systemctl` call.
        log: its output.
    """

    exit_code: int
    unloads: int
    loads: int
    waits: int
    systemctl: list[str]
    log: str


class TestKioskWifiReload:
    """kiosk-wifi-reload, run as its unit runs it, with the kernel, udev and systemd mocked and nothing else on PATH."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Place the script under `tmp_path` with the driver loaded, as after the real fault, and the tools mocked.

        The vendor module holds brcmfmac on both boards, so the `modprobe` mock refuses an unload without
        `--remove-holders`.

        Args:
            tmp_path: the scratch board root.
        """
        self.script = rewrite_or_fail(SCRIPT, tmp_path, BOARD_PATHS, tools=("modprobe", "udevadm", "systemctl"))
        self.calls = tmp_path / "calls"
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        module = tmp_path / "sys/module/brcmfmac"
        module.mkdir(parents=True)
        wlan0 = tmp_path / "sys/class/net/wlan0"
        probed = tmp_path / "probed"
        self.wlan0_returns = tmp_path / "wlan0-returns"
        # kmod 31 exits 1 from an unload with --remove-holders that removed the module (the README, §Conventions)
        mocks = {
            "modprobe": f"""
case " $* " in
*" -r "*)
    case " $* " in *" --remove-holders "*) ;; *) exit 1 ;; esac
    rm -rf "{module}"
    exit 1 ;;
esac
# modprobe of a loaded module exits 0 and does nothing (modprobe(8), --first-time)
[ -e "{module}" ] && exit 0
mkdir -p "{module}"
touch "{probed}"
""",
            "udevadm": f"""
[ "$1" = wait ] || exit 1
rm "{probed}" 2>/dev/null || exit 1
[ -e "{self.wlan0_returns}" ] || exit 1
mkdir -p "{wlan0}"
""",
            "systemctl": "",
        }
        for tool, body in mocks.items():
            mock = self.bin / tool
            mock.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{self.calls}"\nPATH=/usr/bin:/bin\n{body}')
            mock.chmod(0o755)

    def reload(self) -> Run:
        """Run the script once and read what it did.

        Returns:
            What the script did.
        """
        try:
            run = subprocess.run(
                ["/bin/sh", str(self.script)],
                env={"PATH": str(self.bin)},
                capture_output=True,
                text=True,
                check=False,
                timeout=_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as hung:
            log = (hung.stdout or b"") + (hung.stderr or b"")
            pytest.fail(
                f"still running after {_TIMEOUT_S} s, so the {ATTEMPTS}-attempt cap did not end it\n{log.decode()}"
            )
        calls = self.calls.read_text().splitlines() if self.calls.exists() else []
        modprobe = [call.split()[1:] for call in calls if call.startswith("modprobe ")]
        return Run(
            exit_code=run.returncode,
            unloads=sum("-r" in args for args in modprobe),
            loads=sum("-r" not in args for args in modprobe),
            waits=sum(call.startswith("udevadm wait") for call in calls),
            systemctl=[call for call in calls if call.startswith("systemctl ")],
            log=run.stdout + run.stderr,
        )

    @pytest.mark.parametrize(
        ("comes_back", "reloads"),
        [
            pytest.param(True, 1, id="back-past-the-vendor-module"),
            pytest.param(False, ATTEMPTS, id="reloads-fail"),
        ],
    )
    def test_the_reload_brings_wlan0_back_or_fails_the_unit(self, comes_back: bool, reloads: int) -> None:
        """Reloads get past the vendor module that holds brcmfmac; after `ATTEMPTS` that fail, the script fails.

        The unit's `FailureAction=` is the only restart path, so no row may see a `systemctl` call.

        Args:
            comes_back: whether a load that probes the driver brings `wlan0` back.
            reloads: how many unloads, loads and waits the script must have made.
        """
        if comes_back:
            self.wlan0_returns.touch()

        run = self.reload()

        assert (run.exit_code == 0) == comes_back, (
            f"exited {run.exit_code}; want 0 exactly when wlan0 came back ({comes_back})\n{run.log}"
        )
        assert run.unloads == reloads, f"unloaded {run.unloads} times, want {reloads}\n{run.log}"
        assert run.loads == reloads, f"loaded {run.loads} times, want {reloads}\n{run.log}"
        assert run.waits == reloads, f"waited for wlan0 {run.waits} times, want {reloads}\n{run.log}"
        assert run.systemctl == [], f"asked systemctl {run.systemctl}, want no call\n{run.log}"


def test_the_unit_outlasts_the_reloads_own_waits() -> None:
    """`TimeoutStartSec` is longer than `ATTEMPTS` reloads that each wait out the unload and `udevadm wait`.

    A shorter timeout fails a recovery still reloading before it has made its last attempt.
    """
    floor_s = ATTEMPTS * (UNLOAD_WAIT_MS / 1000 + WAIT)

    assert floor_s < TIMEOUT_START_S, (
        f"TimeoutStartSec={TIMEOUT_START_S} s is not above {floor_s} s, the {ATTEMPTS} reloads' own waits: "
        f"each waits {UNLOAD_WAIT_MS} ms for the unload and {WAIT} s for wlan0"
    )
