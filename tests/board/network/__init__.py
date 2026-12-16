"""The board's network, as tests cut it off and load it."""

import contextlib
import dataclasses
import os
import re
import subprocess
import threading
import time
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, NamedTuple

from board.network.outage import Outage
from board.part import Part, invalid_if
from board.unit import Unit

if TYPE_CHECKING:
    from board import Board

_BLOCK_BYTES = 1024 * 1024
# how long the load of TST008 Sustained network load lasts
SUSTAINED_LOAD_SECONDS = 60
# how long past the load the push may run before it is killed as hung
_HANG_GRACE_SECONDS = 60
# the least average rate that counts as the load applied
_LOAD_FLOOR_MB_S = 1.0
# the tx bitrate at or below which the link cannot carry the load: 802.11b's top rate
LINK_FLOOR_MBIT = 11.0
# the rates 802.11b defines, in Mbit/s
_RATES_80211B = (1.0, 2.0, 5.5, 11.0)
_LINK_READ = "iw dev wlan0 link"
_LINK_READ_TIMEOUT_SECONDS = 10
# one read of the board's radio: its boot, the station's counters and wlan0's byte counts
_RADIO_READ = (
    "echo boot_id: $(cat /proc/sys/kernel/random/boot_id); iw dev wlan0 station dump; "
    "echo rx_bytes: $(cat /sys/class/net/wlan0/statistics/rx_bytes); "
    "echo tx_bytes: $(cat /sys/class/net/wlan0/statistics/tx_bytes)"
)
_RADIO_READ_TIMEOUT_SECONDS = 10
# how far the station's connected time may fall short of the host's window before it counts as a reconnect
_RECONNECT_SLACK_SECONDS = 2

# how long before a power cut TST038 puts the last periodic clock save, within the save timer's 15 minutes
_LAST_SAVE_BEHIND_SECONDS = 300


class CutOffBoot(NamedTuple):
    """A boot that started cut off from the network, and the marker logged in it.

    Attributes:
        marker: the line logged in that boot while it was cut off.
        boot_id: the kernel's boot id of that boot.
    """

    marker: str
    boot_id: str


class Link(NamedTuple):
    """The board's Wi-Fi link, as `iw dev wlan0 link` reports its transmit side.

    Attributes:
        tx_mbit: the tx bitrate, in Mbit/s.
        mode: the `MCS n` or `VHT-MCS n` text when present, else `unreported`.
    """

    tx_mbit: float
    mode: str

    @staticmethod
    def properties(link: "Link | str") -> dict[str, object]:
        """The record's properties for a read of the link.

        Args:
            link: the link, or why its read failed.

        Returns:
            The properties, by name: the read's error alone when it failed.
        """
        if isinstance(link, str):
            return {"link_read_error": link}
        return {"link_tx_bitrate_mbit": link.tx_mbit, "link_tx_mode": link.mode}


def parse_link(text: str) -> Link:
    """Read the tx bitrate and its mode from `iw dev wlan0 link` output.

    Args:
        text: the command's stdout.

    Returns:
        The link.

    Raises:
        ValueError: the output has no tx bitrate line.
    """
    found = re.search(r"^\s*tx bitrate:\s*([\d.]+)\s*MBit/s(.*)$", text, re.MULTILINE)
    if not found:
        raise ValueError(f"no tx bitrate line in {text.strip()!r}")
    mode = re.search(r"\b(?:VHT-)?MCS \d+", found.group(2))
    return Link(float(found.group(1)), mode.group(0) if mode else "unreported")


def check_link_fit(link: Link) -> None:
    """Assert the link's tx bitrate is above `LINK_FLOOR_MBIT`.

    Args:
        link: the link read.
    """
    rate = f"tx {link.tx_mbit:g} MBit/s" + (": an 802.11b rate" if link.tx_mbit in _RATES_80211B else "")
    assert link.tx_mbit > LINK_FLOOR_MBIT, f"{rate}, at or below the {LINK_FLOOR_MBIT:g} MBit/s floor"


@dataclasses.dataclass
class Load:
    """A push of random bytes at the board, once it has ended.

    Attributes:
        sent: the bytes written.
        counted: the byte count the board returned, empty if the ssh died.
        seconds: how long the push ran.
        returncode: the ssh's return code.
    """

    sent: int = 0
    counted: str = ""
    seconds: float = 0.0
    returncode: int | None = None

    @property
    def mb_s(self) -> float:
        """The push's average rate, in 10^6 bytes a second; 0 if it never ran."""
        return self.sent / self.seconds / 1e6 if self.seconds else 0.0

    def confirm_applied(self) -> None:
        """Fail the check as invalid unless the board took every byte, at 1 MB/s or more."""
        with invalid_if(
            f"the load was not applied: {self.sent} B at {self.mb_s:.2f} MB/s, the board counted {self.counted!r}"
        ):
            assert self.returncode == 0 and self.counted == str(self.sent) and self.mb_s >= _LOAD_FLOOR_MB_S


@dataclasses.dataclass(frozen=True)
class Radio:
    """The board's radio at one instant: the station's counters, its signal, and wlan0's byte counts.

    Attributes:
        at: the host `time.monotonic()` just before the read.
        done: the host `time.monotonic()` just after it.
        boot_id: the board's boot.
        connected_s: how long the station has been associated.
        signal_dbm: the station's signal.
        tx_failed: frames the board gave up on.
        rx_bytes: wlan0's received bytes.
        tx_bytes: wlan0's sent bytes.
    """

    at: float
    done: float
    boot_id: str
    connected_s: int
    signal_dbm: int
    tx_failed: int
    rx_bytes: int
    tx_bytes: int

    _FIELDS = {
        "boot_id": r"^boot_id:\s*(\S+)",
        "connected_s": r"^\s*connected time:\s*(\d+)",
        "signal_dbm": r"^\s*signal:\s*(-?\d+)",
        "tx_failed": r"^\s*tx failed:\s*(\d+)",
        "rx_bytes": r"^rx_bytes:\s*(\d+)",
        "tx_bytes": r"^tx_bytes:\s*(\d+)",
    }

    @classmethod
    def parse(cls, lines: list[str], at: float, done: float) -> "Radio":
        """Read one `_RADIO_READ`'s output; the first station's counters count.

        Args:
            lines: the read's stdout lines.
            at: the host `time.monotonic()` just before the read.
            done: the host `time.monotonic()` just after it.

        Returns:
            The radio at `at`.

        Raises:
            ValueError: a field is missing, by its name in the read.
        """
        text = "\n".join(lines)
        values: dict[str, Any] = {}
        for name, pattern in cls._FIELDS.items():
            found = re.search(pattern, text, re.MULTILINE)
            if not found or not found.group(1):
                raise ValueError(f"no {name.replace('_', ' ')} in the read")
            values[name] = found.group(1) if name == "boot_id" else int(found.group(1))
        return cls(at=at, done=done, **values)

    @staticmethod
    def properties(before: "Radio | str", after: "Radio | str") -> dict[str, object]:
        """The record's radio properties for a window between two reads.

        A read that failed is its error text, under `radio_read_error_<edge>`: that edge's numbers and every
        delta are left out. Deltas are left out too, with the reason under `radio_window_void`, when the
        window spans a new boot, a counter that went back, or a reconnect of the station: its connected time
        grew by less than the window, less `_RECONNECT_SLACK_SECONDS`. The window runs from the end of the
        before-read to the start of the after-read.

        Args:
            before: the read before the window, or why it failed.
            after: the read after the window, or why it failed.

        Returns:
            The properties, by name.
        """
        properties: dict[str, object] = {}
        for edge, radio in (("before", before), ("after", after)):
            if isinstance(radio, str):
                properties[f"radio_read_error_{edge}"] = radio
            else:
                properties[f"radio_signal_{edge}_dbm"] = radio.signal_dbm
        if isinstance(before, str) or isinstance(after, str):
            return properties
        deltas = {
            "radio_tx_failed_delta": after.tx_failed - before.tx_failed,
            "wlan0_rx_bytes_delta": after.rx_bytes - before.rx_bytes,
            "wlan0_tx_bytes_delta": after.tx_bytes - before.tx_bytes,
        }
        window_s = after.at - before.done
        went_back = [name for name, delta in deltas.items() if delta < 0]
        if after.boot_id != before.boot_id:
            properties["radio_window_void"] = "boot changed"
        elif went_back:
            properties["radio_window_void"] = f"counter went back: {went_back[0]}"
        elif after.connected_s < before.connected_s + window_s - _RECONNECT_SLACK_SECONDS:
            properties["radio_window_void"] = (
                f"station reconnected: connected {before.connected_s} then {after.connected_s} over {window_s:.0f} s"
            )
        else:
            properties.update(deltas, radio_window_s=round(window_s, 1))
        return properties


class Network(Part):
    """The board's network.

    Attributes:
        outage: a scheduled network outage and its record.
    """

    outage: Outage

    def __init__(self, board: "Board") -> None:
        """Bind to the board.

        Args:
            board: the board under test.
        """
        super().__init__(board)
        self.outage = Outage(board)

    def cut_off(self, seconds: float) -> float:
        """Cut the board off the site network at the board itself for `seconds`, then let it back on.

        A timer on the board cuts and restores the network, once boot has completed, so the outage
        cannot land inside kiosk-netcheck's window. Once the restore is due, the board is reconnected. A
        board in a new boot fails the test: the outage restarts a board that has no address
        `Outage.GIVE_UP_SECONDS` after the network returned. Otherwise the outage's record is read, and the
        check is invalid unless it shows the board without an address halfway through.

        Args:
            seconds: how long the network stays cut off.

        Returns:
            The host `time.monotonic()` at which the board let the network back on: the record's `t0`,
            the board's uptime then, mapped from an uptime read whose host instant is taken before it,
            so it is never later than the return.
        """
        self.outage.wait_boot_complete()
        boot = self._board.boot_id()
        cut_at = time.monotonic() + Outage.CUT_DELAY_SECONDS
        self.outage.schedule(seconds)
        time.sleep(max(0.0, cut_at + seconds - time.monotonic()))
        self._board.reconnect()
        assert self._board.boot_id() == boot, (
            "the board restarted during the outage "
            f"(outage.sh restarts a board with no address {Outage.GIVE_UP_SECONDS} s after the network returns)"
        )
        read_at = time.monotonic()
        uptime_s, record = self.outage.uptime_and_record()
        with invalid_if(f"the record does not show the board cut off and back: {record.lines}"):
            assert record.cut is not None and record.restored is not None
            assert record.offline_at((record.cut + record.restored) / 2)
        return read_at - (uptime_s - record.restored)

    def restart_cut_off(self, *, power_cut: bool) -> CutOffBoot:
        """Cut the board off the site network, take it down, and have the next boot log a marker while still cut off.

        The next boot is armed first (`Outage.arm_next_boot`): its network is cut from wpa_supplicant's start,
        it logs a uuid marker once its journal is flushed, and it restores the network after
        `Outage.BOOT_HOLD_SECONDS`. The board is cut off now and goes down `Outage.RESTART_LEAD_SECONDS` later:
        restarted cleanly by itself, or, for `power_cut`, with its power cut through the bench's plug. Once
        the board answers again, the wait is for the journal's live file to be ended by the first
        synchronisation (`kiosk-journal-rotate.service`). The check is invalid unless the board's record shows
        the boot the marker was logged in: the one now running, with no address and an unsynchronised clock
        at the marker, cut off and then restored; or if the rotate did not run.

        Args:
            power_cut: cut the power instead of restarting; needs the bench's switched plug. The periodic clock
                save is stopped and its last save put `_LAST_SAVE_BEHIND_SECONDS` back, then the journal starts a
                new file, so the power cut comes after a journal file the last periodic save predates.

        Returns:
            The boot and its marker.
        """
        board = self._board
        marker = str(uuid.uuid4())
        old_boot = board.boot_id()
        self.outage.arm_next_boot(marker)
        cut_off = self.outage.cut_off_restart_command(then_restart=not power_cut)
        if power_cut:
            board.cleanup.callback(board.reconnect)
            board.cleanup.callback(board.run, "systemctl start kiosk-clock-epoch-save.timer")
            board.run(
                "systemctl stop kiosk-clock-epoch-save.timer || true; "
                f"touch -d @{int(time.time()) - _LAST_SAVE_BEHIND_SECONDS} /usr/lib/clock-epoch && journalctl --rotate",
                check=True,
            )
            board.run(cut_off, check=True)
            time.sleep(Outage.RESTART_LEAD_SECONDS)
            with invalid_if("the board was not cut off the network before its power was"):
                assert not board.opens_a_shell()
            board.cut_power(boot_id=old_boot)
        else:
            board.restart_with(cut_off)
        boot_id = board.boot_id()
        _uptime_s, record = self.outage.uptime_and_record()
        with invalid_if(f"the record does not show the boot the marker was logged in cut off and back: {record.lines}"):
            assert boot_id != old_boot and record.boot == boot_id, "the board is not in the boot that was cut off"
            assert record.marker is not None, "the marker was not logged"
            assert not record.marker.has_ipv4, "the board had an address when the marker was logged"
            assert not record.marker.synchronized, "the clock was synchronised when the marker was logged"
            assert record.cut is not None and record.restored is not None, "the network was not cut and restored"
            assert record.cut < record.marker.uptime < record.restored, "the marker was logged outside the cut-off"
            assert record.offline_at(record.marker.uptime), "the record does not show the board without an address"
        with invalid_if("the journal's live file was not ended after the clock was synchronised"):
            board.seconds_until(Unit(board, "kiosk-journal-rotate.service").is_active)
        return CutOffBoot(marker, boot_id)

    def link(self) -> "Link | str":
        """Read the board's link once; `iw` exiting non-zero, or output with no tx bitrate, is returned as why.

        A board that does not answer raises one of `Board.ERRORS`, as any read of it does: that is not a
        link that could not be read.

        Returns:
            The link now, or the reason the read failed.
        """
        try:
            lines = self._board.run(_LINK_READ, check=True, timeout=_LINK_READ_TIMEOUT_SECONDS).stdout
            return parse_link("\n".join(lines))
        except (AssertionError, ValueError) as error:
            return str(error)

    @staticmethod
    def confirm_link_carries_load(link: "Link | str") -> None:
        """Fail the check as invalid unless the link was read and is above the floor, before any load.

        Args:
            link: the link, or why its read failed.

        Raises:
            AssertionError: the link could not be read, or its tx bitrate is at or below the floor; the
                message says the check is invalid.
        """
        if isinstance(link, str):
            with invalid_if("the link could not be read"):
                raise AssertionError(link)
        with invalid_if("the link was not fit for the load"):
            check_link_fit(link)

    def radio(self) -> "Radio | str":
        """Read the board's radio once; a read that fails is returned as why, never raised.

        Returns:
            The radio now, or the reason the read failed.
        """
        at = time.monotonic()
        try:
            lines = self._board.run(_RADIO_READ, check=True, timeout=_RADIO_READ_TIMEOUT_SECONDS).stdout
            return Radio.parse(lines, at, time.monotonic())
        except (AssertionError, ValueError, *self._board.ERRORS) as error:
            return str(error) or type(error).__name__

    @contextlib.contextmanager
    def load(self, seconds: float) -> Generator["Load"]:
        """Push random bytes at the board for `seconds`, from this host over an ssh of its own.

        The push starts on entry and ends by itself; the exit waits for it, and leaves how it went on the
        `Load`, whose `confirm_applied` judges it once the test has judged the panel.

        Args:
            seconds: how long to push.

        Yields:
            Load: the push, which runs while the body runs.
        """
        ssh = self._board.fresh_ssh_argv("ConnectTimeout=10", "ServerAliveInterval=15", "ServerAliveCountMax=4")
        push = subprocess.Popen([*ssh, "wc -c"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._board.cleanup.callback(push.wait)
        self._board.cleanup.callback(push.kill)
        hung = threading.Timer(seconds + _HANG_GRACE_SECONDS, push.kill)
        self._board.cleanup.callback(hung.cancel)
        hung.start()
        load = Load()
        with ThreadPoolExecutor(max_workers=1) as pool:
            pushed = pool.submit(self._push, push, seconds)
            yield load
            load.sent, load.counted, load.seconds = pushed.result()
        load.returncode = push.returncode

    @staticmethod
    def _push(ssh: subprocess.Popen, seconds: float) -> tuple[int, str, float]:
        """Write random blocks to `ssh` for `seconds`, then close it and read back the board's count.

        Args:
            ssh: the ssh whose stdin takes the blocks and whose stdout returns the board's byte count.
            seconds: how long to write.

        Returns:
            The bytes written, the count the board returned (empty if the ssh died), and the seconds the
            push took.
        """
        assert ssh.stdin is not None and ssh.stdout is not None, "the push's ssh is opened with both pipes"
        started = time.monotonic()
        sent = 0
        try:
            while time.monotonic() < started + seconds:
                ssh.stdin.write(os.urandom(_BLOCK_BYTES))
                sent += _BLOCK_BYTES
            ssh.stdin.close()
            counted = ssh.stdout.read().decode(errors="replace").strip()
        except OSError:  # the ssh died or was killed
            counted = ""
        ssh.wait()
        return sent, counted, time.monotonic() - started
