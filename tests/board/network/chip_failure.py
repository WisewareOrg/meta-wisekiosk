"""A restart whose next boot has its WiFi chip fail before the board joins its network, as a rejected firmware does."""

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, cast

from board.part import Part, invalid_if
from board.unit import Unit

if TYPE_CHECKING:
    from board import Board

_SRC = Path(__file__).resolve().parent / "chip-failure.sh"
_SCRIPT = "/data/test-chip-failure.sh"
_RECORD = "/data/test-chip-failure.record"
_UNIT = "test-chip-failure.service"
_GIVE_UP_UNIT = "test-chip-failure-give-up"
_NEVER_WORKED = "the chip never worked in that boot"
_DID_NOT_FAIL = "the chip did not fail before the appliance joined its network"
_STARTED_AGAIN = "the chip was started again after it failed"


class ChipFailure(Part):
    """A restart whose next boot has its WiFi chip fail early, through a one-boot hook in /etc.

    Attributes:
        GIVE_UP_SECONDS: the uptime at which the hook's give-up restarts a boot whose `wlan0` has no IPv4
            address. It is later than TST041's and TST042's bounds, and early enough that the boot after it
            answers inside `Board.restart`'s wait.
    """

    GIVE_UP_SECONDS = 180

    def __init__(self, board: "Board") -> None:
        """Bind to the board.

        Args:
            board: the board under test.
        """
        super().__init__(board)
        self._hook = Unit(board, _UNIT)

    def restart_with(self, *, whole_boot: bool) -> float:
        """Restart the board, its next boot having the WiFi chip fail early, and read the hook's record.

        The hook's script and record go on `/data` and its unit in `/etc` (`Unit.install`), enabled to run once
        at the next boot. The unit removes itself first (`Unit.removal`), and the script then arms a restart of
        that boot at `GIVE_UP_SECONDS` of uptime for when `wlan0` has no address, and waits for `wlan0`. Before
        the supplicant starts, it removes the vendor module `brcmfmac_wcc`, which gives the chip back as a
        rejected firmware does. It skips the removal when the appliance's recovery has already run: that is a
        real failure, and it is recorded. With `whole_boot`, every later load of the driver in that boot
        fails. The script, record, unit and give-up go when the test ends, and `remove_files` removes what a
        dead run left. Once the board answers, the record is read in one command, which makes the same
        one-read overstatement `Config.boot_without_config`'s check makes. The check is invalid if the chip
        never worked in that boot or did not fail before the appliance joined its network. With `whole_boot`
        it is also invalid if the chip was started again after it failed, which the board answering in the
        faulted boot shows.

        Args:
            whole_boot: whether every load of the driver in that boot fails, not only the first.

        Returns:
            The host `time.monotonic()` before the restart, from `Board.restart`.
        """
        board = self._board
        board.put(str(_SRC), _SCRIPT)
        board.cleanup.callback(board.run, f"rm -f {_SCRIPT} {_RECORD}", check=True)
        board.cleanup.callback(board.run, f"systemctl stop {_GIVE_UP_UNIT}.timer")
        board.run(f"rm -f {_RECORD}", check=True)
        self._hook.install(self._hook_unit(whole_boot))
        restarted_at = board.restart()

        booted, *lines = board.run(
            f"cat /proc/sys/kernel/random/boot_id; cat {_RECORD} 2>/dev/null || true", check=True
        ).stdout
        record = dict(line.split("=", 1) for line in lines)
        with invalid_if(_DID_NOT_FAIL):
            assert "boot" in record, "the hook did not run, or could not remove its unit"
            assert record.get("give_up") == "1", f"the hook could not arm its give-up: {record}"
        with invalid_if(_NEVER_WORKED):
            assert record.get("wlan0") == "1", f"wlan0 did not appear in the boot after the restart: {record}"
        stimulus = "real-fault" if record.get("recovery") == "started" else "injected"
        if stimulus == "injected":
            with invalid_if(_DID_NOT_FAIL):
                assert record.get("recovery") == "none", (
                    f"the hook could not tell whether the recovery had run: {record}"
                )
                assert record.get("rc") == "0", f"removing brcmfmac_wcc returned {record.get('rc')}: {record}"
                assert record.get("wlan0_after") == "0", f"wlan0 was still there after the injection: {record}"
        if whole_boot:
            with invalid_if(_STARTED_AGAIN):
                assert booted != record["boot"], f"the board answered in the boot its chip failed in ({stimulus})"
        cast("Callable[[str, object], None]", board.fixture("record_property"))("stimulus", stimulus)
        return restarted_at

    def remove_files(self) -> None:
        """Remove the hook's unit, script and record, if a run left them."""
        self._hook.remove()
        self._board.run(f"rm -f {_SCRIPT} {_RECORD}", check=True)

    def _hook_unit(self, whole_boot: bool) -> str:
        """The hook's unit file.

        Args:
            whole_boot: whether every load of the driver in that boot fails.

        Returns:
            The unit's text.
        """
        return (
            "[Unit]\n"
            "Description=Fail the WiFi chip once, early in the next boot\n"
            "DefaultDependencies=no\n"
            "RequiresMountsFor=/data\n"
            "After=systemd-remount-fs.service\n"
            "Before=wpa_supplicant.service\n"
            "[Service]\n"
            "Type=oneshot\n"
            "TimeoutStartSec=infinity\n"
            f"ExecStartPre=/bin/sh -c '{self._hook.removal}'\n"
            f"ExecStart=/bin/sh {_SCRIPT} {_RECORD} {self.GIVE_UP_SECONDS} {_GIVE_UP_UNIT} {int(whole_boot)}\n"
            "[Install]\n"
            "WantedBy=sysinit.target\n"
        )
