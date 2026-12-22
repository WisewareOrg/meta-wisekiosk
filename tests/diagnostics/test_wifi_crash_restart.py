"""Diagnostics: one crash restart, recording what the WiFi chip did at the boots after it.

Once the boot is marked good it sends a kernel crash, then records, for each boot after the crash, the
kernel's firmware-download failure, the lines of the appliance's recovery (`kiosk-wifi-reload`), the test
give-up's line, set when it restarted the boot, and when the chip's firmware started; and the seconds
until the instance was back. It judges nothing.

    just kiosk-diagnose <board> -k wifi_crash_restart -rP
"""

from collections.abc import Callable

from board import Board
from board.network.chip_failure import FaultBoot


def test_wifi_crash_restart(board: Board, record_property: Callable[[str, object], None]) -> None:
    """Crash-restart the board once, then record when the instance was back and each later boot's WiFi chip.

    Args:
        board: the board under test.
        record_property: records the seconds until the instance was back and each boot's WiFi chip.
    """
    armed = board.network.give_up.arm()
    assert armed, "the give-up is not armed; no crash was sent"

    board.system.wait_good_marked()
    last_boot = board.boot_id()
    since = board.crash_kernel()
    record_property("back_s", board.seconds_until(board.app.is_up, since=since))
    boots = board.network.chip_failure.boots_since(last_boot).items()
    for n, (boot_id, lines) in enumerate(boots, start=1):
        boot = FaultBoot.parse(lines)
        record_property(
            f"boot_{n}",
            {
                "boot_id": boot_id,
                "fault": boot.fault,
                "recovery": list(boot.recovery),
                "test_give_up": boot.test_give_up,
                "wlan0_s": boot.wlan0_s,
            },
        )
