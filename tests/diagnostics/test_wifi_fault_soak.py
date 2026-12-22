"""Diagnostics: a soak of crash restarts, watching for a WiFi chip that fails its firmware at boot.

Each restart is a kernel crash once the boot is marked good. It records, for each boot after the crash, the
kernel's firmware-download failure, the lines of the appliance's recovery (`kiosk-wifi-reload`), the test
give-up's line, set when it restarted the boot, and when the chip's firmware started; per restart, the seconds
until the instance was back; and how many restarts it made. It stops at the first boot with a firmware-download
failure or a recovery line, or after N restarts. It judges nothing.

Outside the regression suite: it restarts the board many times and holds it for hours, so it runs by hand,
through the bench driver, only when the restart count is given:

    just kiosk-diagnose <board> -k wifi_fault_soak -rP --wifi-soak-restarts <N>
"""

from collections.abc import Callable

import pytest
from board import Board
from board.network.chip_failure import FaultBoot


@pytest.mark.wifi_soak
def test_wifi_fault_soak(
    board: Board, request: pytest.FixtureRequest, record_property: Callable[[str, object], None]
) -> None:
    """Crash-restart the board until a boot shows the WiFi chip failing or the recovery acting, or N restarts pass.

    Args:
        board: the board under test.
        request: reaches the run's `--wifi-soak-restarts`.
        record_property: records each boot's WiFi chip, each restart's seconds until the instance was back, and
            how many restarts were made.
    """
    restarts = request.config.getoption("--wifi-soak-restarts")
    armed = board.network.give_up.arm()
    assert armed, "the give-up is not armed; no crash was sent"

    boots = 0
    restart = 0
    for restart in range(1, restarts + 1):
        board.system.wait_good_marked()
        last_boot = board.boot_id()
        since = board.crash_kernel()
        record_property(f"back_s_{restart}", board.seconds_until(board.app.is_up, since=since))
        seen = False
        for boot_id, lines in board.network.chip_failure.boots_since(last_boot).items():
            boot = FaultBoot.parse(lines)
            boots += 1
            record_property(
                f"boot_{boots}",
                {
                    "boot_id": boot_id,
                    "fault": boot.fault,
                    "recovery": list(boot.recovery),
                    "test_give_up": boot.test_give_up,
                    "wlan0_s": boot.wlan0_s,
                },
            )
            seen = seen or boot.fault is not None or bool(boot.recovery)
        if seen:
            break
    record_property("restarts", restart)
