"""The board's operating system: its clock and the network time that corrects it, its time zone, memory and log."""

import time
import uuid
from typing import TYPE_CHECKING

from board.part import ExecutionError, Part, invalid_if
from board.system import start_logs
from board.system.failing_start import FailingStart
from board.system.memory import Memory
from board.system.start_logs import CleanupOrder, StartMarker
from board.unit import Unit

if TYPE_CHECKING:
    from board import Board

# how long the cleanup of a snapshot of the whole journal may take on the board
_CLEANUP_ORDER_TIMEOUT_SECONDS = 900
# how long journald may take to move to the log put back
_RESTORE_LOG_TIMEOUT_SECONDS = 60

# how long before a power cut TST038 puts the last clock save, short of the period of kiosk-clock-epoch-save.timer
_LAST_SAVE_BEHIND_SECONDS = 300

# the clock timesyncd restores at boot
_CLOCK_FILE = "/data/systemd-timesync/clock"
# the clock PID 1 starts a boot at, no earlier than its modification time
_EPOCH_FILE = "/usr/lib/clock-epoch"
# how far back TST015 Clock set wrong sets the clock, and how far from that the clock at timesyncd's
# start may be for the restart to have come up still wrong
_CLOCK_WRONG_BY_SECONDS = 3 * 24 * 3600
_STILL_WRONG_WITHIN_SECONDS = 24 * 3600
# the clock agrees with the network's time this close to the host's
_AGREES_WITHIN_SECONDS = 5
# where a zone set lands instead of the rootfs's /etc
_ETC_OVERLAY_DIR = "/run/tst026"


class System(Part):
    """The board's operating system.

    Attributes:
        failing_start: starts that fail early.
        memory: memory over a long run, and the kernel's record of what it killed for it.
    """

    failing_start: FailingStart
    memory: Memory

    def __init__(self, board: "Board") -> None:
        """Bind to the board.

        Args:
            board: the board under test.
        """
        super().__init__(board)
        self.failing_start = FailingStart(board)
        self.memory = Memory(board)

    def restart_with_clock_wrong(self) -> float:
        """Set the clock and both recorded clocks three days back, and restart the board.

        The recorded clocks are what three days powered off leave: the one PID 1 starts the boot at and
        the one timesyncd restores. timesyncd is stopped first, so it cannot put the clock right before
        the restart; when the test ends the clocks are set to the host's and timesyncd started again. The
        check is invalid if the clock did not come up still wrong, as the clock at timesyncd's start shows; a
        timesyncd that never starts fails it.

        Returns:
            The host `time.monotonic()` at which the board started up again, taken from before the uptime
            read, so never later than the start.
        """
        self._board.cleanup.callback(self._board.run, "systemctl start systemd-timesyncd", check=True)
        self._board.cleanup.callback(self._put_clock_right)
        self._board.run("systemctl stop systemd-timesyncd", check=True)
        self._set_clock(int(time.time()) - _CLOCK_WRONG_BY_SECONDS)
        self._board.restart()
        read_at = time.monotonic()
        started_up = read_at - self._board.uptime_s()
        behind_s = self.clock_at_timesyncd_start_behind_s()
        with invalid_if("the clock was not still wrong after the restart"):
            assert abs(behind_s - _CLOCK_WRONG_BY_SECONDS) < _STILL_WRONG_WITHIN_SECONDS, f"{behind_s:.0f} s behind"
        return started_up

    def clock_agrees(self) -> bool:
        """Whether the board's clock agrees with the network's time, which the host's is synchronised to.

        Returns:
            True if it is within 5 s of the host's; False if the clock could not be read.
        """
        date = self._board.run("date +%s")
        if date.returncode != 0 or not date.text.isdigit():
            return False
        return abs(int(date.text) - time.time()) <= _AGREES_WITHIN_SECONDS

    def mark_log(self, text: str) -> None:
        """Write `text` to the board's log, under the identifier `kiosk-log-marker`.

        Args:
            text: the line.
        """
        self._board.run(f"echo {text} | systemd-cat -t kiosk-log-marker", check=True)

    def log_markers(self) -> list[str]:
        """Read the lines written to the board's log under the identifier `kiosk-log-marker`, in every boot.

        Returns:
            The lines.

        Raises:
            ExecutionError: the log could not be read; a wait takes it as a read that does not hold.
        """
        journal = self._board.run("journalctl -t kiosk-log-marker -o cat --no-pager")
        if journal.returncode != 0:
            raise ExecutionError("journalctl -t kiosk-log-marker", journal.stdout, journal.stderr)
        return journal.stdout

    def restart_logging_marker(self, *, power_cut: bool) -> StartMarker:
        """Restart the board, with the start that follows logging a marker before its journal is flushed.

        The next start is armed first (`_arm_marker`). The board is then restarted cleanly, or, for
        `power_cut`, has its power cut through the board's plug. Once the board answers, the wait is for
        the journal's live file to be ended by the first synchronisation (`kiosk-journal-rotate.service`).
        The check is invalid unless the board is in a new boot and the marker is proven logged in it, by
        the kernel log, before `kiosk-journal-flush.service` started; or if the rotate did not run.

        Args:
            power_cut: cut the power instead of restarting; needs the board's switched plug.

        Returns:
            The marker and the boot it was logged in.
        """
        board = self._board
        marker = str(uuid.uuid4())
        old_boot = board.boot_id()
        board.cleanup.callback(self.remove_start_marker_files)
        self._arm_marker(marker, before="kiosk-journal-flush.service")
        if power_cut:
            board.cut_power()
        else:
            board.restart()
        boot_id = board.boot_id()
        with invalid_if("the board is not in a new boot"):
            assert boot_id != old_boot
        self._confirm_marker_logged_before("kiosk-journal-flush.service", marker)
        with invalid_if("the journal's live file was not ended after the clock was synchronised"):
            board.seconds_until(Unit(board, "kiosk-journal-rotate.service").is_active)
        return StartMarker(marker, boot_id)

    def restart_with_log_storage_late(self) -> str:
        """Restart the board, its log storage as flashing the card leaves it and mounted last, logging a marker first.

        The log on `/data` is set aside, and what an earlier start made of it in the root file system, under the mount
        point, is removed, so the start finds no log folder on either; `/var/log` is in memory and starts empty. The
        rest of `/data` stays. A one-shot unit (`_arm_marker`) holds back both units that mount `/data`
        (`start_logs.STORAGE_MOUNTERS`) until nothing else in the start is running, so all that is left waits for the
        storage; then it logs the marker, lets the mount go and removes itself. If that removal failed, the unit is
        removed before this returns, while the board still runs the slot the unit is in. The log is put back when the
        test ends (`restore_log`). The check is invalid unless the start came to rest before the marker, and the marker
        is proven logged before the storage was mounted.

        Returns:
            The marker, once the storage is mounted.
        """
        board = self._board
        marker = str(uuid.uuid4())
        board.cleanup.callback(self.restore_log)
        board.cleanup.callback(self.remove_start_marker_files)
        self._arm_marker(marker, before=start_logs.STORAGE_MOUNTERS, hold=start_logs.HOLD_UNTIL_QUIET)
        root = "/run/test-root"
        board.run(
            f"mkdir -p {root} && mount --bind / {root} && "
            f"(rm -rf {root}{start_logs.LOG_DIR}; removed=$?; umount {root} && exit $removed)",
            check=True,
        )
        board.restart_with(
            f"test ! -e {start_logs.LOG_ASIDE_DIR} && mv {start_logs.LOG_DIR} {start_logs.LOG_ASIDE_DIR} "
            "&& systemctl reboot"
        )
        board.seconds_until(Unit(board, "data.mount").is_active)
        lines = self._confirm_marker_logged_before("data.mount", marker)
        with invalid_if(f"the log storage was not mounted after everything that does not wait for it: {lines}"):
            assert f"quiet {start_logs.QUIET_READS}" in lines
        self.remove_start_marker_files()
        return marker

    def log_folder_on_storage(self) -> bool:
        """Whether the log's folder is on the mounted `/data`.

        Returns:
            True if it is.
        """
        return self._board.run(f"test -d {start_logs.LOG_DIR}/journal").returncode == 0

    def restore_log(self) -> None:
        """Put back the log `restart_with_log_storage_late` set aside, if there is one, and delete the log since then.

        journald lets go of `/data` for the swap; only what it logs during the swap is added to the log put back.
        """
        self._board.run(
            f"if [ -d {start_logs.LOG_ASIDE_DIR} ]; then journalctl --relinquish-var && rm -rf {start_logs.LOG_DIR} "
            f"&& mv {start_logs.LOG_ASIDE_DIR} {start_logs.LOG_DIR} && journalctl --flush; fi",
            check=True,
            timeout=_RESTORE_LOG_TIMEOUT_SECONDS,
        )

    def save_clock_behind_newest_log(self) -> None:
        """Leave the newest journal file newer than the last scheduled save of the clock.

        Stops `kiosk-clock-epoch-save.timer`, puts the saved clock's time `_LAST_SAVE_BEHIND_SECONDS` back, then
        has the journal start a new file. The timer is started again when the test ends.
        """
        board = self._board
        board.cleanup.callback(board.run, "systemctl start kiosk-clock-epoch-save.timer")
        board.run("systemctl stop kiosk-clock-epoch-save.timer", check=True)
        board.run(f"touch -d @{int(time.time()) - _LAST_SAVE_BEHIND_SECONDS} {_EPOCH_FILE}", check=True)
        board.run("journalctl --rotate", check=True)

    def cleanup_order(self, start: StartMarker) -> CleanupOrder:
        """Read the order in which the board's own cleanup deletes its archived journal files.

        Hard-links the archived files into a snapshot on `/data`, and deletes them from it one at a time with
        `journalctl --vacuum-files`, the call journald's own cleanup makes; the board's journal is left as it
        was. The snapshot is removed when the test ends. A marker the snapshot does not hold is not invalid: the
        board's cleanup had already deleted it, so it went before any older log. The check is invalid only if
        the snapshot holds no log of another boot.

        Args:
            start: the marker and the boot it was logged in.

        Returns:
            The order, step by step.
        """
        board = self._board
        board.put(start_logs.SCRIPT_SRC, start_logs.SCRIPT_PATH)
        journald_boot_id = start.boot_id.replace("-", "")
        printed = board.run(
            f"/bin/sh {start_logs.SCRIPT_PATH} {start_logs.SNAPSHOT_DIR} {start.marker} {journald_boot_id}",
            check=True,
            timeout=_CLEANUP_ORDER_TIMEOUT_SECONDS,
        ).stdout
        order = CleanupOrder.parse(printed)
        before = order.steps[0]
        with invalid_if(f"the snapshot could not show the order: {before}"):
            assert before.older_boots > 0, "no log of an earlier boot is in an archived file"
        return order

    def remove_start_marker_files(self) -> None:
        """Remove the marker unit, its record, and the journal snapshot with its script, if present."""
        Unit(self._board, start_logs.MARKER_UNIT).remove()
        self._board.run(
            f"rm -rf {start_logs.SNAPSHOT_DIR} {start_logs.SCRIPT_PATH} {start_logs.MARKER_RECORD_PATH}", check=True
        )

    def _confirm_marker_logged_before(self, unit: str, marker: str) -> list[str]:
        """Fail the check as invalid unless this start logged `marker` before `unit` started.

        Args:
            unit: the unit the marker had to precede.
            marker: the line `_arm_marker` had the start log.

        Returns:
            What was read: the marker unit's record, the marker's lines in the kernel log, and when `unit` started.
        """
        lines = self._board.run(
            f"cat {start_logs.MARKER_RECORD_PATH} 2>/dev/null; dmesg | grep -F {marker} | sed 's/^/kmsg /'; "
            f"systemctl show -p InactiveExitTimestampMonotonic {unit}",
            check=True,
        ).stdout
        logged_at = next((float(line.split()[1]) for line in lines if line.startswith("marker ")), None)
        started = next((int(line.split("=", 1)[1]) / 1e6 for line in lines if line.startswith("InactiveExit")), 0.0)
        with invalid_if(f"the start did not log the marker before {unit}: {lines}"):
            assert logged_at is not None, "the marker unit did not run"
            assert any(line.startswith("kmsg ") for line in lines), "the marker is not in the kernel log"
            assert started > 0, f"{unit} did not start"
            assert logged_at < started, f"the marker was logged at {logged_at} s, {unit} started at {started} s"
        return lines

    def _arm_marker(self, marker: str, *, before: str, hold: str = "") -> None:
        """Have the next start log `marker` before it starts `before`, until the test ends.

        Puts a one-shot unit in `/etc`, enabled for `sysinit.target`, ordered after journald and before
        `before`. It logs `marker` under `kiosk-log-marker` into the runtime journal,
        which the flush then moves to `/data`. It also writes it to the kernel log, which the journal's cleanup
        cannot delete, as proof the start logged it. It records its uptime in `/run`, and removes itself. It holds
        nothing on `/data`. The caller removes it when the test ends (`remove_start_marker_files`),
        and `install_candidate` removes what a dead run left.

        Args:
            marker: the line the start logs.
            before: the unit, or units separated by spaces, that start only once the marker is logged.
            hold: shell commands the unit runs before it logs the marker, each ended by `;`.
        """
        unit = Unit(self._board, start_logs.MARKER_UNIT)
        # `$$` is systemd's literal `$`
        command = (
            f"{hold}echo {marker} | systemd-cat -t kiosk-log-marker; echo {marker} > /dev/kmsg; "
            f'read up _ < /proc/uptime; echo "marker $$up" >> {start_logs.MARKER_RECORD_PATH}'
        )
        unit.install(
            "[Unit]\n"
            "DefaultDependencies=no\n"
            "After=systemd-journald.service\n"
            f"Before={before}\n"
            "[Service]\n"
            "Type=oneshot\n"
            f"ExecStart=/bin/sh -c '{command}'\n"
            f"ExecStartPost=-/bin/sh -c '{unit.removal}'\n"
            "[Install]\n"
            "WantedBy=sysinit.target\n"
        )

    def utc_offset(self) -> str:
        """Read the local time's offset from UTC, as `date +%z` prints it.

        Returns:
            The offset, e.g. `+0900`.
        """
        return self._board.run("date +%z", check=True).text

    def overlay_etc(self) -> None:
        """Overlay /etc, so a time zone set lands in /run and never writes the rootfs, until the test ends.

        What a dead run left of the overlay is cleared first. timedated is stopped before the mount, so
        the next `timedatectl` starts it inside the overlay. When the test ends, /etc is unmounted, and
        asserted back as it was.
        """
        board = self._board
        board.run("while findmnt -n /etc >/dev/null; do umount -l /etc || exit 1; done", check=True)
        board.run(f"rm -rf {_ETC_OVERLAY_DIR}", check=True)
        localtime = board.run("readlink /etc/localtime", check=True).text
        board.run(f"modprobe overlay && mkdir -p {_ETC_OVERLAY_DIR}/upper {_ETC_OVERLAY_DIR}/work", check=True)
        board.cleanup.callback(board.run, f"rm -rf {_ETC_OVERLAY_DIR}", check=True)
        board.run("systemctl stop systemd-timedated", check=True)
        board.run(
            f"mount -t overlay tst026 -o lowerdir=/etc,upperdir={_ETC_OVERLAY_DIR}/upper,"
            f"workdir={_ETC_OVERLAY_DIR}/work /etc",
            check=True,
        )
        board.cleanup.callback(self._unmount_etc, localtime)

    def set_timezone(self, zone: str) -> None:
        """Set the time zone over the air, with `timedatectl`.

        Args:
            zone: the zone's name, e.g. `Asia/Tokyo`.
        """
        self._board.run(f"timedatectl set-timezone {zone}", check=True)

    def _unmount_etc(self, localtime: str) -> None:
        """Stop timedated and unmount the /etc overlay; assert it is gone and `/etc/localtime` is as it was.

        Args:
            localtime: where `/etc/localtime` pointed before the overlay.
        """
        self._board.run("systemctl stop systemd-timedated")
        self._board.run("umount -l /etc", check=True)
        assert self._board.run("findmnt -n /etc").returncode != 0, "the /etc overlay is still mounted"
        restored = self._board.run("readlink /etc/localtime", check=True).text
        assert restored == localtime, f"/etc/localtime is {restored}, expected {localtime}"

    def _set_clock(self, epoch: int) -> None:
        """Set the clock to `epoch`, and record it as the clock PID 1 and timesyncd start the next boot at.

        Args:
            epoch: seconds since the epoch.
        """
        self._board.run(f"date -s @{epoch} && touch {_CLOCK_FILE} {_EPOCH_FILE}", check=True)

    def _put_clock_right(self) -> None:
        """Set the clock to the host's, unless it already agrees, and record it."""
        if not self.clock_agrees():
            self._board.run(f"date -s @{int(time.time())}", check=True)
        self._board.run(f"touch {_CLOCK_FILE} {_EPOCH_FILE}", check=True)

    def clock_at_timesyncd_start_behind_s(self) -> float:
        """How far the clock was behind the host's when timesyncd started this boot.

        timesyncd starts before it can reach a time server, so the clock then is the one the restart
        brought up. PID 1 keeps the start's wall-clock and monotonic times, so the read does not depend
        on the journal, whose cap cleanup can delete a boot's first file. The shell can answer before
        timesyncd starts, so the read waits for its start.

        Returns:
            The seconds behind.
        """

        def started() -> dict[str, str] | None:
            """Read timesyncd's start times.

            Returns:
                The fields, None until timesyncd has started.
            """
            shown = self._board.run(
                "systemctl show --timestamp=unix -p ExecMainStartTimestamp -p ExecMainStartTimestampMonotonic "
                "systemd-timesyncd",
                check=True,
            ).stdout
            fields = dict(line.split("=", 1) for line in shown if "=" in line)
            return fields if fields.get("ExecMainStartTimestampMonotonic", "0") != "0" else None

        fields = self._board.wait_for(started)
        started_wall = float(fields["ExecMainStartTimestamp"].lstrip("@"))
        started_mono = int(fields["ExecMainStartTimestampMonotonic"]) / 1e6
        host_at_start = time.time() - (self._board.uptime_s() - started_mono)
        return host_at_start - started_wall
