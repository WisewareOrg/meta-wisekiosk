"""The network outage `outage.sh` injects: scheduled on the board, its record read back."""

import tempfile
from pathlib import Path
from typing import NamedTuple

from board.part import Part
from board.unit import Unit

_SUITE = Path(__file__).resolve().parents[2] / "target_suite"
_SRC = _SUITE / "outage.sh"
_CUT_OFF_SRC = _SUITE / "cut-off-restart.sh"
_SCRIPT_PATH = "/tmp/test-outage.sh"
_CUT_OFF_PATH = "/tmp/test-cut-off-restart.sh"
_CUT_OFF_UNIT = "test-cut-off-restart"
# the script and drop-in that cut the network from wpa_supplicant's start in the next boot
_BOOT_SCRIPT_PATH = "/data/test-cut-off-boot.sh"
_DROP_IN_DIR = "/etc/systemd/system/wpa_supplicant.service.d"
_DROP_IN_PATH = f"{_DROP_IN_DIR}/test-cut-off-boot.conf"
# the margin past the hold and the give-up, after which a board with no address restarts whatever the script did
_FAILSAFE_MARGIN_SECONDS = 60
_RECORD_PATH = "/tmp/test-outage.record"
_UNIT = "test-outage"
# how far apart the script's traces can fall: its one-second sleep plus the wpa_cli and ip reads
_TRACE_SPAN_SECONDS = 2


class MarkerRead(NamedTuple):
    """What the outage script saw of the board when it logged its marker.

    Attributes:
        uptime: the board's uptime then.
        has_ipv4: whether wlan0 had an IPv4 address.
        synchronized: whether timesyncd had synchronised the clock.
    """

    uptime: float
    has_ipv4: bool
    synchronized: bool


class OutageRecord(NamedTuple):
    """What the outage script's record holds.

    Attributes:
        cut: the board uptime at which the script cut the network, None if it has not.
        restored: the board uptime at which the script brought the network back (its `t0`), None if
            it has not.
        lines: the record's lines.
        boot: the boot the script ran in, None if its record has no `boot` line.
        marker: the marker's log line, None if the script has not logged one.
    """

    cut: float | None
    restored: float | None
    lines: list[str]
    boot: str | None = None
    marker: MarkerRead | None = None

    @classmethod
    def from_lines(cls, lines: list[str]) -> "OutageRecord":
        """Parse the record's lines.

        Args:
            lines: the record's lines, as the board holds them.

        Returns:
            The record, from the first `cut`, `t0`, `boot` and `marker` lines; a field with no line is None.
        """
        first = {}
        boot = None
        marker = None
        for line in lines:
            fields = line.split()
            if fields[:1] in (["cut"], ["t0"]) and fields[0] not in first:
                first[fields[0]] = float(fields[1])
            elif fields[:1] == ["boot"] and len(fields) == 2 and boot is None:
                boot = fields[1]
            elif fields[:1] == ["marker"] and len(fields) == 4 and marker is None:
                marker = MarkerRead(float(fields[1]), fields[2] == "has_ipv4=1", fields[3] == "synchronized=1")
        return cls(first.get("cut"), first.get("t0"), lines, boot, marker)

    def offline_at(self, uptime: float) -> bool:
        """Whether the record shows the board cut off at `uptime`: inside the outage, with no IPv4 address.

        The script traces each second; every trace within a trace's span of `uptime` must show no address.

        Args:
            uptime: the board's uptime.

        Returns:
            True if the record shows it.
        """
        near = [
            line.split()[3]
            for line in self.lines
            if line.startswith("trace ") and abs(float(line.split()[1]) - uptime) <= _TRACE_SPAN_SECONDS
        ]
        inside = self.cut is not None and self.restored is not None and self.cut < uptime < self.restored
        return inside and bool(near) and all(has == "has_ipv4=0" for has in near)


class Outage(Part):
    """A network outage `outage.sh` holds on the board, and the record it keeps of it.

    Attributes:
        CUT_DELAY_SECONDS: the delay `systemd-run` waits before the script cuts, so the scheduling
            command returns first.
        GIVE_UP_SECONDS: how long after the network returns the script waits for an address before it
            reboots the board.
    """

    CUT_DELAY_SECONDS = 3
    GIVE_UP_SECONDS = 180
    # how long the network stays cut from wpa_supplicant's start; the restore lands inside kiosk-netcheck's
    # 120 s wait for the network, so the boot's slot is still marked
    BOOT_HOLD_SECONDS = 60
    # how long after the cut the board goes down, or the host cuts its power
    RESTART_LEAD_SECONDS = 5

    def wait_boot_complete(self) -> None:
        """Wait for boot-complete.target, so an outage cannot land inside kiosk-netcheck's window."""
        self._board.seconds_until(Unit(self._board, "boot-complete.target").is_active)

    def schedule(self, outage_s: float) -> None:
        """Copy the outage script to the board and start it on a timer, until the test ends.

        The SSHDriver is disconnected last, while the board is still up. When the test ends, the
        SSHDriver reconnects, the units stop, the network the record names is un-pinned, and the
        files are removed.

        Args:
            outage_s: how long the script holds the network off, in seconds.
        """
        self._board.put(str(_SRC), _SCRIPT_PATH)
        self._board.cleanup.callback(self._board.run, f"rm -f {_SCRIPT_PATH} {_RECORD_PATH}")
        self._board.cleanup.callback(self._unpin)
        self._board.run_later(
            _UNIT, self.CUT_DELAY_SECONDS, f"/bin/sh {_SCRIPT_PATH} {outage_s} {self.GIVE_UP_SECONDS}"
        )
        self._board.cleanup.callback(self._board.reconnect)
        self._board.disconnect()

    def arm_next_boot(self, marker: str) -> None:
        """Arm the next boot to start cut off the network, and to log `marker` while it is.

        Puts `outage.sh` on `/data` and a drop-in on `wpa_supplicant.service` in `/etc`. At wpa_supplicant's
        start the drop-in deletes itself, starts the script for `BOOT_HOLD_SECONDS`, and starts a timer
        that restarts the board if it still has no address `BOOT_HOLD_SECONDS`, `GIVE_UP_SECONDS` and a
        margin later. The pin lives in memory only, so a boot after that one is not cut off. With the
        script missing the drop-in does nothing. When the test ends, both files are removed
        (`disarm_next_boot`); `install_candidate` removes what a dead run left.

        Args:
            marker: the line the boot logs, under `kiosk-log-marker`.
        """
        board = self._board
        failsafe_s = self.BOOT_HOLD_SECONDS + self.GIVE_UP_SECONDS + _FAILSAFE_MARGIN_SECONDS
        text = (
            "[Service]\n"
            f"ExecStartPost=-/bin/rm -f {_DROP_IN_PATH}\n"
            "ExecStartPost=-/usr/bin/systemd-run --unit=test-cut-off-boot --collect --no-block "
            f"/bin/sh {_BOOT_SCRIPT_PATH} {self.BOOT_HOLD_SECONDS} {self.GIVE_UP_SECONDS} {marker}\n"
            "ExecStartPost=-/usr/bin/systemd-run --unit=test-cut-off-failsafe --collect --no-block "
            f"--on-active={failsafe_s} /bin/sh -c 'ip -4 -o addr show dev wlan0 | grep -q inet || systemctl reboot'\n"
        )
        board.cleanup.callback(self.disarm_next_boot)
        board.put(str(_SRC), _BOOT_SCRIPT_PATH)
        with tempfile.NamedTemporaryFile("w", suffix=".conf") as drop_in:
            drop_in.write(text)
            drop_in.flush()
            board.run(f"mkdir -p {_DROP_IN_DIR}", check=True)
            board.put(drop_in.name, _DROP_IN_PATH)
        board.run("sync", check=True)

    def disarm_next_boot(self) -> None:
        """Remove the drop-in and the script `arm_next_boot` put on the board, and the record they left."""
        self._board.run(
            f"rm -f {_DROP_IN_PATH} {_BOOT_SCRIPT_PATH} {_RECORD_PATH}; rmdir {_DROP_IN_DIR} 2>/dev/null; sync",
            check=True,
        )

    def cut_off_restart_command(self, then_restart: bool) -> str:
        """Put the cut-off script on the board and return the command that starts it as a transient unit.

        The script cuts the network now. `RESTART_LEAD_SECONDS` later it restarts the board, or, for
        `then_restart` False, holds the cut for the host to cut the power and un-pins after 120 s. The
        script and its unit are removed when the test ends.

        Args:
            then_restart: whether the script restarts the board.

        Returns:
            The command, for the board's shell.
        """
        board = self._board
        board.put(str(_CUT_OFF_SRC), _CUT_OFF_PATH)
        board.cleanup.callback(board.run, f"rm -f {_CUT_OFF_PATH}")
        units = f"{_CUT_OFF_UNIT}.service"
        board.cleanup.callback(board.run, f"systemctl stop {units}; systemctl reset-failed {units}")
        action = "reboot" if then_restart else "hold"
        lead = self.RESTART_LEAD_SECONDS
        return f"systemd-run --unit={_CUT_OFF_UNIT} --collect /bin/sh {_CUT_OFF_PATH} {lead} {action}"

    def uptime_and_record(self) -> tuple[float, OutageRecord]:
        """Read the board's uptime and the record, in one command.

        Returns:
            The uptime, and the record; empty if the board holds none.
        """
        lines = self._board.run(f"cat /proc/uptime; cat {_RECORD_PATH} 2>/dev/null || true", check=True).stdout
        return float(lines[0].split()[0]), OutageRecord.from_lines(lines[1:])

    def read_record(self) -> OutageRecord:
        """Read the record as the board holds it, over the SSHDriver.

        Returns:
            The record; empty if the board holds none.
        """
        return OutageRecord.from_lines(self._board.run(f"cat {_RECORD_PATH} 2>/dev/null || true", check=True).stdout)

    def _unpin(self) -> None:
        """Release the network the record names from the bssid the script pinned it to."""
        for line in self.read_record().lines:
            fields = line.split()
            if fields[:1] == ["id"] and len(fields) == 2:
                self._board.run(f"wpa_cli -i wlan0 set_network {fields[1]} bssid any")
                return
