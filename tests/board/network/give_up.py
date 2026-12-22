"""A way back for a board a test left off its network, which depends on nothing the board's own recovery ships."""

from typing import TYPE_CHECKING

from board.part import Part
from board.unit import Unit

if TYPE_CHECKING:
    from board import Board

TAG = "kiosk-test-give-up"


class GiveUp(Part):
    """A timer in `/etc` that restarts any boot where `wlan0` has no IPv4 address at `UPTIME_SECONDS` of uptime.

    It logs `gave up at <uptime>` under `kiosk-test-give-up` before the restart; an `ip` that fails reads as no
    address. It holds for every boot until it is removed. The restarts it makes are bounded by the
    bootloader's boot attempts (docs/updates.md, "Falling back"), after which the board falls back to the other
    slot, which carries no give-up. It is not `outage.sh`'s give-up, which is timed from the network's return.

    Attributes:
        UPTIME_SECONDS: the board uptime at which the timer fires. It is later than every bound TST041 and
            TST042 set (`tests/target_suite/test_back_on_the_panel.py`), and early enough that the boot it
            restarts into answers inside the wait of `Board.restart`, which `ChipFailure.restart_with` is
            inside while the give-up counts.
    """

    UPTIME_SECONDS = 180

    def __init__(self, board: "Board") -> None:
        """Bind to the board and name its two units.

        Args:
            board: the board under test.
        """
        super().__init__(board)
        self._service = Unit(board, f"{TAG}.service")
        self._timer = Unit(board, f"{TAG}.timer")

    def arm(self) -> bool:
        """Install and enable the give-up for every boot from the next, until the test ends.

        Returns:
            Whether systemd reads its timer as enabled.
        """
        # `$$` is systemd's literal `$`
        command = (
            "ip -4 addr show dev wlan0 | grep -q inet || "
            '{ read up _ < /proc/uptime; echo "gave up at $$up"; systemctl reboot; }'
        )
        self._service.install(
            "[Unit]\n"
            "Description=Restart a board a test left with no address\n"
            "[Service]\n"
            "Type=oneshot\n"
            f"SyslogIdentifier={TAG}\n"
            f"ExecStart=/bin/sh -c '{command}'\n"
        )
        self._timer.install(
            "[Unit]\n"
            "Description=Restart a board a test left with no address\n"
            "[Timer]\n"
            f"OnBootSec={self.UPTIME_SECONDS}\n"
            "AccuracySec=1s\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        )
        return self._board.run(f"systemctl is-enabled {self._timer.name}").text == "enabled"

    def remove(self) -> None:
        """Remove the timer and its service; quiet when a run left neither."""
        self._timer.remove()
        self._service.remove()
