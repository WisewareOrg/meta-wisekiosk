"""A WiFi chip failed early in a boot, as the driver leaves one that rejects its firmware, and the boots that follow."""

import json
import re
import uuid
from typing import TYPE_CHECKING, NamedTuple

from board.network import give_up
from board.part import Part, invalid_if
from board.unit import Unit

if TYPE_CHECKING:
    from board import Board

# the journal identifier of the hook's lines
HOOK_TAG = "kiosk-test-wifi-fault"
# the journal identifier of the appliance's own recovery, and its unit
RECOVERY_TAG = "kiosk-wifi-reload"
_RECOVERY_UNIT = f"{RECOVERY_TAG}.service"
# makes every later load of the driver fail, for the rest of the boot: /run is gone at the next
_EVERY_LOAD_RULE_DIR = "/run/modprobe.d"
_EVERY_LOAD_RULE = f"{_EVERY_LOAD_RULE_DIR}/kiosk-test-wifi-fault.conf"
# the kernel lines of a failed firmware download and of a chip started, which both boards' chips print
_FAULT = "dongle image file download failed"
_FIRMWARE = "brcmf_c_preinit_dcmds: Firmware:"
_JOURNAL_READ_TIMEOUT_SECONDS = 60
# an item's conditions under which the check is invalid
_NEVER_WORKED = "the chip never worked in that boot"
_DID_NOT_FAIL = "the chip did not fail before the appliance joined its network"
_STARTED_AGAIN = "the chip was started again after it failed"
# a `journalctl -o short-monotonic` line: `[ uptime] host identifier[pid]: message`
_LINE = re.compile(r"^\[\s*(?P<uptime>[\d.]+)\] \S+ (?P<identifier>[^\s\[:]+)(?:\[\d+\])?: (?P<message>.*)$")


class Injection(NamedTuple):
    """A restart in whose next boot the WiFi chip failed.

    Attributes:
        since: the host `time.monotonic()` taken before the restart was asked for, from `Board.restart`.
        stimulus: `injected` when the hook failed the chip; `real-fault` when the chip had already failed and
            been started again by the appliance before the hook could.
    """

    since: float
    stimulus: str


class FaultBoot(NamedTuple):
    """One boot's WiFi chip, as its journal tells it.

    Attributes:
        fault: the kernel's line for a failed firmware download, None if the boot had none.
        firmware_s: the uptime of each start of the chip's firmware, which comes just before `wlan0`.
        recovery: the appliance's recovery lines.
        gave_up: the give-up's line, None if it did not restart the boot.
        injected_s: the uptime the hook logged its injection at, None if it did not inject.
    """

    fault: str | None
    firmware_s: tuple[float, ...]
    recovery: tuple[str, ...]
    gave_up: str | None
    injected_s: float | None

    @property
    def wlan0_s(self) -> float | None:
        """The uptime the chip's firmware first started at, just before `wlan0` appeared; None if it never did."""
        return self.firmware_s[0] if self.firmware_s else None

    @classmethod
    def parse(cls, lines: list[str]) -> "FaultBoot":
        """Read one boot's lines, as `ChipFailure.boots_since` gives them.

        Args:
            lines: the boot's `journalctl -o short-monotonic` lines.

        Returns:
            The boot's WiFi chip.
        """
        fault, gave_up, injected_s = None, None, None
        firmware_s: list[float] = []
        recovery: list[str] = []
        for line in lines:
            found = _LINE.match(line)
            if not found:
                continue
            identifier, message = found["identifier"], found["message"]
            if identifier == "kernel" and _FAULT in message and fault is None:
                fault = message
            elif identifier == "kernel" and _FIRMWARE in message:
                firmware_s.append(float(found["uptime"]))
            elif identifier == RECOVERY_TAG:
                recovery.append(message)
            elif identifier == give_up.TAG and message.startswith("gave up at"):
                gave_up = message
            elif identifier == HOOK_TAG and message.startswith("injected "):
                injected_s = float(message.split()[1])
        return cls(fault, tuple(firmware_s), tuple(recovery), gave_up, injected_s)


class ChipFailure(Part):
    """A one-boot hook in `/etc` that fails the WiFi chip as soon as `wlan0` appears, and the journal it leaves.

    The hook takes the chip from the driver by removing the vendor module `brcmfmac_wcc`, which releases the
    chip as a rejected firmware does. It acts only once it has removed itself, and only while
    `Network.give_up` is armed.
    """

    def __init__(self, board: "Board") -> None:
        """Bind to the board and name the hook's unit.

        Args:
            board: the board under test.
        """
        super().__init__(board)
        self._hook = Unit(board, f"{HOOK_TAG}.service")

    def restart_with(self, *, every_load: bool) -> Injection:
        """Restart the board with its WiFi chip failed early in the boot that follows, before it joins its network.

        The board must first be marked good in a full boot (`System.wait_good_marked`). The give-up is armed,
        then the hook installed, until the test ends; the board is restarted, and the first boot after it is
        read from its journal. With `every_load`, every later load of the driver in that boot fails too. The
        check is invalid if the chip never worked in that boot, or did not fail before the appliance joined
        its network, which includes a hook that could not remove itself or ran more than once; with
        `every_load`, also if the chip was started again after it failed, or had already failed and been
        started again before the hook ran.

        Args:
            every_load: also fail every later load of the driver in that boot.

        Returns:
            The instant the restart was asked for, and which stimulus took.
        """
        board = self._board
        board.system.wait_good_marked()
        with invalid_if(_DID_NOT_FAIL):
            assert board.network.give_up.arm(), "the give-up could not be armed, so no restart was made"
        nonce = str(uuid.uuid4())
        self._hook.install(self._hook_unit(nonce, every_load=every_load))
        before = board.boot_id()

        since = board.restart()

        first_id, lines = next(iter(self.boots_since(before).items()))
        boot = FaultBoot.parse(lines)
        hook = [found["message"] for found in map(_LINE.match, lines) if found and found["identifier"] == HOOK_TAG]
        if not hook:
            with invalid_if(_NEVER_WORKED):
                assert boot.firmware_s, f"no injection line and no firmware start in boot {first_id}"
            with invalid_if(_DID_NOT_FAIL):
                assert hook, f"the injection did not run; the boot's firmware download failure: {boot.fault}"
        starts = [line for line in hook if line.startswith("start nonce=")]
        with invalid_if(_DID_NOT_FAIL):
            assert starts, f"the hook could not remove itself, so it did not inject: {hook}"
            assert len(starts) == 1, f"the hook ran more than once: {starts}"
            assert starts[0].startswith(f"start nonce={nonce} "), f"the hook that ran is not this run's: {hook}"
            assert "skipped: no give-up" not in hook, f"the hook found no give-up armed: {hook}"
        if "real-fault" in hook:
            with invalid_if(_STARTED_AGAIN):
                assert not every_load, f"the chip had already failed and been started again: {boot.recovery}"
            return Injection(since, "real-fault")
        with invalid_if(_DID_NOT_FAIL):
            assert not every_load or "rule=1" in hook, f"the every-load rule was not written: {hook}"
            readings = next((line for line in hook if line.startswith("wlan0_before=")), "")
            before = dict(field.split("=", 1) for field in readings.split())
            assert before == {"wlan0_before": "1", "wcc_before": "1"}, f"the chip was not there to fail: {hook}"
            injected_s = boot.injected_s
            assert injected_s is not None, f"the injection did not finish: {hook}"
            injected = next(line for line in hook if line.startswith("injected "))
            outcome = dict(field.split("=", 1) for field in injected.split()[2:])
            assert outcome["rc"] == "0", f"removing brcmfmac_wcc returned {outcome['rc']}"
            assert outcome["wlan0_after"] == "0", "wlan0 was still present after the injection"
        if every_load:
            with invalid_if(_STARTED_AGAIN):
                later = [s for s in boot.firmware_s if s > injected_s]
                assert not later, f"the firmware started at {later} s, after the injection at {injected_s} s"
        return Injection(since, "injected")

    def boots_since(self, boot_id: str) -> dict[str, list[str]]:
        """Read the journal of each boot after `boot_id`, kept to the lines about the WiFi chip.

        Args:
            boot_id: the boot to read after, as `Board.boot_id` gives it.

        Returns:
            Each later boot's id, in order, with its brcmf kernel lines, the recovery's lines, the give-up's and
            the hook's, as `journalctl -o short-monotonic` prints them.
        """
        listed = self._board.run(
            "journalctl --list-boots -o json", check=True, timeout=_JOURNAL_READ_TIMEOUT_SECONDS
        ).stdout
        # journalctl lists boot ids without the dashes /proc/sys/kernel/random/boot_id has
        ids = [boot["boot_id"] for boot in sorted(json.loads("\n".join(listed)), key=lambda boot: boot["index"])]
        later = ids[ids.index(boot_id.replace("-", "")) + 1 :]
        return {later_id: self._chip_lines(later_id) for later_id in later}

    def remove(self) -> None:
        """Remove the hook, if a dead run left it."""
        self._hook.remove()

    def _chip_lines(self, boot_id: str) -> list[str]:
        """Read one boot's lines about the WiFi chip.

        Args:
            boot_id: the boot, as journalctl lists it.

        Returns:
            Its brcmf kernel lines, and the recovery's, the give-up's and the hook's lines, in order.
        """
        tags = " + ".join(f"SYSLOG_IDENTIFIER={tag}" for tag in (RECOVERY_TAG, give_up.TAG, HOOK_TAG))
        lines = self._board.run(
            f"journalctl -b {boot_id} -o short-monotonic --no-pager _TRANSPORT=kernel + {tags}",
            check=True,
            timeout=_JOURNAL_READ_TIMEOUT_SECONDS,
        ).stdout
        return [line for line in lines if (found := _LINE.match(line)) and _about_the_chip(found)]

    def _hook_unit(self, nonce: str, *, every_load: bool) -> str:
        """The hook's unit, which runs once `wlan0` appears, before the supplicant can join the network.

        It is ordered after the `wlan0` device, so it starts only once `wlan0` exists, and after the rootfs is
        remounted, so it can remove itself. It removes itself first, and runs nothing more if that fails. Then it
        logs `nonce`, the boot and the uptime; stops with `skipped: no give-up` unless the give-up's
        timer is enabled, or with `real-fault` if the appliance's recovery has already run in this boot; with
        `every_load`, writes the rule that fails every later load of the driver and logs `rule=<1|0>`,
        stopping on 0; logs `wlan0_before=<1|0> wcc_before=<1|0>`, stopping with `not ready` unless both are
        1; removes `brcmfmac_wcc`; and logs `injected <uptime> rc=<rc> wlan0_after=<1|0>`.

        Args:
            nonce: this run's mark on the hook's first line.
            every_load: write the rule that fails every later load of the driver.

        Returns:
            The unit file.
        """
        rule = (
            f'if mkdir -p {_EVERY_LOAD_RULE_DIR} && echo "install brcmfmac /bin/false" > {_EVERY_LOAD_RULE}; '
            "then echo rule=1; else echo rule=0; exit 0; fi; "
            if every_load
            else ""
        )
        # `$$` is systemd's literal `$`
        hook = (
            "read up _ < /proc/uptime; "
            f'echo "start nonce={nonce} boot=$$(cat /proc/sys/kernel/random/boot_id) uptime=$$up"; '
            f'[ "$$(systemctl is-enabled {give_up.TAG}.timer)" = enabled ] || '
            '{ echo "skipped: no give-up"; exit 0; }; '
            f'[ "$$(systemctl show -p InactiveExitTimestampMonotonic --value {_RECOVERY_UNIT})" = 0 ] || '
            "{ echo real-fault; exit 0; }; "
            f"{rule}"
            "if [ -e /sys/class/net/wlan0 ]; then wb=1; else wb=0; fi; "
            "if [ -e /sys/module/brcmfmac_wcc ]; then cb=1; else cb=0; fi; "
            'echo "wlan0_before=$$wb wcc_before=$$cb"; '
            '[ "$$wb$$cb" = 11 ] || { echo "not ready"; exit 0; }; '
            "modprobe -r brcmfmac_wcc; rc=$$?; read up _ < /proc/uptime; "
            "if [ -e /sys/class/net/wlan0 ]; then w=1; else w=0; fi; "
            'echo "injected $$up rc=$$rc wlan0_after=$$w"'
        )
        return (
            "[Unit]\n"
            "Description=Fail the WiFi chip once, as soon as it appears in the next boot\n"
            "DefaultDependencies=no\n"
            "After=systemd-journald.service systemd-remount-fs.service sys-subsystem-net-devices-wlan0.device\n"
            "Before=wpa_supplicant.service\n"
            "[Service]\n"
            "Type=oneshot\n"
            "RemainAfterExit=yes\n"
            f"SyslogIdentifier={HOOK_TAG}\n"
            f"ExecStartPre=/bin/sh -c '{self._hook.removal}'\n"
            f"ExecStart=/bin/sh -c '{hook}'\n"
            "[Install]\n"
            "WantedBy=sys-subsystem-net-devices-wlan0.device\n"
        )


def _about_the_chip(found: re.Match[str]) -> bool:
    """Whether a journal line is about the WiFi chip: a brcmf kernel line, or a line of the recovery, give-up or hook.

    Args:
        found: the line, matched by `_LINE`.

    Returns:
        True if it is.
    """
    return found["identifier"] != "kernel" or "brcmf" in found["message"]
