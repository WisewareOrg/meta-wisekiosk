"""A way back for a board a test left off its network, which depends on nothing the board's own recovery ships."""

from typing import TYPE_CHECKING

from board.part import Part
from board.unit import Unit

if TYPE_CHECKING:
    from board import Board

# the uptime at which a boot with no address restarts: past both bounds a WiFi chip failure is judged by and
# the recovery's latest restart, and inside the wait of `Board.restart`
GIVE_UP_AT_SECONDS = 180
# the journal identifier of its lines
TAG = "kiosk-test-give-up"


class GiveUp(Part):
    """A timer in `/etc` that restarts the board in any boot where `wlan0` has no IPv4 address at 180 s of uptime.

    It logs `gave up at <uptime>` under `kiosk-test-give-up` before the restart; an `ip` that fails reads as no
    address. It holds for every boot until it is removed. The restarts it makes are bounded by the
    bootloader: three boots in a row that are not marked good fall back to the other slot, which carries no
    give-up. It is not `outage.sh`'s give-up, which is timed from the network's return.
    """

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
            f"OnBootSec={GIVE_UP_AT_SECONDS}\n"
            "AccuracySec=1s\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        )
        return self._board.run(f"systemctl is-enabled {self._timer.name}").text == "enabled"

    def remove(self) -> None:
        """Remove the timer and its service; quiet when a run left neither."""
        self._timer.remove()
        self._service.remove()
