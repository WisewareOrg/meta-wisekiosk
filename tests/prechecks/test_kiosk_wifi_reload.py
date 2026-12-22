"""The shipped kiosk-wifi-reload script brings back a WiFi chip that failed at boot, or restarts when that is safe."""

import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

import pytest
from repo_tree import ROOT
from shipped_script import rewrite
from slot_library import BOOTED_BAD, BOOTED_STATUS_UNKNOWN, BOTH_BAD, DEFAULT_SLOTS, Slot, SlotLibrary

SCRIPT = ROOT / "meta-wisekiosk/recipes-core/kiosk-netcheck/files/kiosk-wifi-reload"
BOARD_PATHS = re.compile(
    r"(?<![\w./-])(?:/sys/class/net/wlan0|/sys/module/brcmfmac|/proc/uptime|/proc/mounts|/data\b"
    r"|/usr/lib/kiosk-netcheck/kiosk-slots\.sh)"
)
REBOOT = ["--no-block reboot"]
UNLOAD_FAILED = re.compile(r"unload failed \(attempt (\d+)\)")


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
MAX_RESTARTS = knob("MAX_RESTARTS")
assert ATTEMPTS >= 2, f"ATTEMPTS is {ATTEMPTS}: with one attempt, back-between-attempts is back-before-decision"


class Wlan0(NamedTuple):
    """When `wlan0` appears. A wait brings it back only if the load before it probed the driver.

    Attributes:
        when: `present` at entry, `back` on a wait that succeeds, `late` just after a wait times out, or `never`.
        wait: the `udevadm wait`, counted from 1, that `back` or `late` applies to.
    """

    when: str
    wait: int


PRESENT = Wlan0("present", 0)
NEVER = Wlan0("never", 0)


def back(wait: int) -> Wlan0:
    """`wlan0` appears on a wait, which succeeds.

    Args:
        wait: the wait, counted from 1.

    Returns:
        The arrangement.
    """
    return Wlan0("back", wait)


def late(wait: int) -> Wlan0:
    """A wait times out and `wlan0` appears just after.

    Args:
        wait: the wait, counted from 1.

    Returns:
        The arrangement.
    """
    return Wlan0("late", wait)


class Given(NamedTuple):
    """The board the script runs on.

    Attributes:
        wlan0: when `wlan0` appears.
        loaded: whether `brcmfmac` is loaded at entry.
        held: whether a vendor module holds `brcmfmac`.
        unloads_fail: whether every `modprobe -r` exits 1 and removes nothing.
        loads_fail: whether every load fails.
        slots: the slots `rauc status` lists; `None` makes `rauc` fail.
        proven: each slot's bootname and the hash its proof holds.
        count: the recovery-restart count, as `SlotLibrary.set_count` takes it.
        data_mounted: whether `/data` is mounted.
    """

    wlan0: Wlan0 = NEVER
    loaded: bool = True
    held: bool = False
    unloads_fail: bool = False
    loads_fail: bool = False
    slots: Sequence[Slot] | None = DEFAULT_SLOTS
    proven: tuple[tuple[str, str], ...] = ()
    count: int | str | None = None
    data_mounted: bool = True


class Then(NamedTuple):
    """What the script must have done.

    Attributes:
        unloads: the `modprobe -r` calls.
        loads: the loads.
        waits: the `udevadm wait` calls.
        systemctl: each `systemctl` call's arguments.
        count: the recovery-restart count afterwards, as `SlotLibrary.count` reads it.
        unload_failed: the attempts whose unload its log reports failed.
    """

    unloads: int
    loads: int
    waits: int
    systemctl: list[str]
    count: str | None
    unload_failed: tuple[int, ...] = ()


class Decision(NamedTuple):
    """What the script did.

    Attributes:
        exit_code: its exit status.
        unloads: the `modprobe -r` calls.
        loads: the loads.
        waits: the `udevadm wait` calls.
        systemctl: each `systemctl` call's arguments.
        count: the count afterwards, as `SlotLibrary.count` reads it.
        unload_failed: the attempts whose unload its log reports failed.
        log: its output.
    """

    exit_code: int
    unloads: int
    loads: int
    waits: int
    systemctl: list[str]
    count: str | None
    unload_failed: tuple[int, ...]
    log: str


class TestKioskWifiReload:
    """kiosk-wifi-reload, run as its unit runs it, with the kernel, udev, RAUC and systemd mocked."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Place the script and the slot library at their installed paths under `tmp_path`, with every tool mocked.

        Args:
            tmp_path: the scratch board root.
        """
        self.root = tmp_path
        self.slots = SlotLibrary(tmp_path)
        assert not self.slots.left, f"the library names board paths the rewrite does not move: {self.slots.left}"
        self.script, left = rewrite(
            SCRIPT, "/usr/bin/kiosk-wifi-reload", tmp_path, BOARD_PATHS, tools=("modprobe", "udevadm", "systemctl")
        )
        assert not left, f"the script names board paths the rewrite does not move: {left}"
        self.calls = tmp_path / "calls"
        self.wlan0 = tmp_path / "sys/class/net/wlan0"
        self.module = tmp_path / "sys/module/brcmfmac"
        mocks = {
            "modprobe": f"""
case " $* " in
*" -r "*)
    [ -e "{tmp_path}/unloads-fail" ] && exit 1
    case " $* " in *" --remove-holders "*) ;; *) [ -e "{tmp_path}/held" ] && exit 1 ;; esac
    rm -rf "{self.module}"
    [ -e "{tmp_path}/held" ] || exit 0
    rm -f "{tmp_path}/held"
    exit 1 ;;
esac
[ -e "{tmp_path}/loads-fail" ] && exit 1
[ -e "{self.module}" ] && exit 0
mkdir -p "{self.module}"
touch "{tmp_path}/probed"
""",
            "udevadm": f"""
[ "$1" = wait ] || exit 1
rm "{tmp_path}/probed" 2>/dev/null || exit 1
[ "$(grep -c '^udevadm wait' "{self.calls}")" = "$(cat "{tmp_path}/wlan0-wait")" ] || exit 1
mkdir -p "{self.wlan0}"
[ "$(cat "{tmp_path}/wlan0-when")" = back ]
""",
            "systemctl": "",
        }
        for tool, body in mocks.items():
            mock = self.slots.bin / tool
            mock.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{self.calls}"\n{body}')
            mock.chmod(0o755)
        (tmp_path / "proc").mkdir(exist_ok=True)
        (tmp_path / "proc/uptime").write_text("100.00 50.00\n")

    def decide(self, given: Given) -> Decision:
        """Arrange the board, run the script once, and read what it did.

        Args:
            given: the board.

        Returns:
            What the script did.
        """
        if given.wlan0 == PRESENT:
            self.wlan0.mkdir(parents=True)
        (self.root / "wlan0-when").write_text(given.wlan0.when)
        (self.root / "wlan0-wait").write_text(str(given.wlan0.wait))
        if given.loaded:
            self.module.mkdir(parents=True)
        markers = {"held": given.held, "unloads-fail": given.unloads_fail, "loads-fail": given.loads_fail}
        for marker in (name for name, on in markers.items() if on):
            (self.root / marker).touch()
        self.slots.write_status(given.slots)
        for bootname, bundle_hash in given.proven:
            self.slots.prove(bootname, bundle_hash)
        self.slots.set_count(given.count)
        self.slots.mount_data(given.data_mounted)

        run = subprocess.run(["sh", str(self.script)], env=self.slots.env, capture_output=True, text=True)

        log = run.stdout + run.stderr
        calls = self.calls.read_text().splitlines() if self.calls.exists() else []
        modprobe = [call.split()[1:] for call in calls if call.startswith("modprobe ")]
        return Decision(
            exit_code=run.returncode,
            unloads=sum("-r" in args for args in modprobe),
            loads=sum("-r" not in args for args in modprobe),
            waits=sum(call.startswith("udevadm wait") for call in calls),
            systemctl=[call.removeprefix("systemctl ") for call in calls if call.startswith("systemctl ")],
            count=self.slots.count(),
            unload_failed=tuple(int(attempt) for attempt in UNLOAD_FAILED.findall(log)),
            log=log,
        )

    @pytest.mark.parametrize(
        ("given", "then"),
        [
            pytest.param(Given(wlan0=PRESENT), Then(0, 0, 0, [], None), id="present-on-entry"),
            pytest.param(Given(wlan0=back(1)), Then(1, 1, 1, [], None), id="back-after-1"),
            pytest.param(Given(wlan0=back(1), loaded=False), Then(0, 1, 1, [], None), id="not-loaded"),
            pytest.param(
                Given(wlan0=back(1), unloads_fail=True),
                Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, REBOOT, "1", unload_failed=tuple(range(1, ATTEMPTS + 1))),
                id="unload-fails",
            ),
            pytest.param(Given(loads_fail=True), Then(1, ATTEMPTS, ATTEMPTS, REBOOT, "1"), id="load-fails"),
            pytest.param(Given(wlan0=back(1), held=True), Then(1, 1, 1, [], None), id="held-by-vendor-module"),
            pytest.param(Given(wlan0=late(1)), Then(1, 1, 1, [], None), id="back-between-attempts"),
            pytest.param(Given(), Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, REBOOT, "1"), id="restart-booted-good"),
            pytest.param(
                Given(wlan0=late(ATTEMPTS)), Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, [], None), id="back-before-decision"
            ),
            pytest.param(
                Given(slots=BOOTED_BAD, proven=(("B", "hB"),)),
                Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, REBOOT, "1"),
                id="fallback-proven",
            ),
            pytest.param(Given(slots=BOOTED_BAD), Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, [], None), id="fallback-unproven"),
            pytest.param(Given(slots=BOTH_BAD), Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, [], None), id="no-good-fallback"),
            pytest.param(Given(slots=None), Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, [], None), id="rauc-unreadable"),
            pytest.param(
                Given(
                    slots=(Slot("A", "inactive", "good", "hA"), Slot("B", "inactive", "good", "hB")),
                    proven=(("B", "hB"),),
                ),
                Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, [], None),
                id="no-booted-slot",
            ),
            pytest.param(
                Given(slots=BOOTED_STATUS_UNKNOWN, proven=(("B", "hB"),)),
                Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, [], None),
                id="booted-status-unknown",
            ),
            pytest.param(
                Given(slots=BOOTED_STATUS_UNKNOWN, proven=(("A", "hA"), ("B", "hB"))),
                Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, REBOOT, "1"),
                id="booted-status-unknown-all-proven",
            ),
            pytest.param(
                Given(count=MAX_RESTARTS),
                Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, [], str(MAX_RESTARTS)),
                id="count-at-cap",
            ),
            pytest.param(
                Given(count=MAX_RESTARTS - 1),
                Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, REBOOT, str(MAX_RESTARTS)),
                id="count-below-cap",
            ),
            pytest.param(
                Given(count="unreadable"), Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, [], "unreadable"), id="count-unreadable"
            ),
            pytest.param(
                Given(count="unwritable"), Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, [], None), id="count-unwritable"
            ),
            pytest.param(
                Given(data_mounted=False), Then(ATTEMPTS, ATTEMPTS, ATTEMPTS, [], None), id="data-not-mounted"
            ),
        ],
    )
    def test_the_reload_decides(self, given: Given, then: Then) -> None:
        """Up to `ATTEMPTS` reloads bring `wlan0` back; only when they fail does it restart, and only where it is safe.

        Args:
            given: the board.
            then: what the script must have done.
        """
        decision = self.decide(given)

        assert decision.exit_code == 0, f"exited {decision.exit_code}; every decided outcome exits 0\n{decision.log}"
        assert decision.unloads == then.unloads, f"unloaded {decision.unloads} times, want {then.unloads}"
        assert decision.loads == then.loads, f"loaded {decision.loads} times, want {then.loads}"
        assert decision.waits == then.waits, f"waited for wlan0 {decision.waits} times, want {then.waits}"
        assert decision.systemctl == then.systemctl, f"asked systemctl {decision.systemctl}, want {then.systemctl}"
        assert decision.count == then.count, f"left the restart count {decision.count!r}, want {then.count!r}"
        assert decision.unload_failed == then.unload_failed, (
            f"reported failed unloads on attempts {decision.unload_failed}, want {then.unload_failed}\n{decision.log}"
        )
