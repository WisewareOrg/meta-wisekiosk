"""Diagnostics: whether a clean shutdown dates `/usr/lib/clock-epoch`, where PID 1 starts the next boot's clock.

Dates the file two days back while the clock is synchronised, restarts the board with `systemctl reboot`,
and records how far the clock was behind the host's when timesyncd started the new boot. Near zero, the
shutdown save dated the file; about two days, it did not. Cleanup dates the file with the clock. It
judges nothing.

Runs by hand on a running board, through the bench driver:

    just kiosk-diagnose <board> -k shutdown_clock_save -rP
"""

import time
from collections.abc import Callable

import pytest
from board import Board

_EPOCH_FILE = "/usr/lib/clock-epoch"
_BACK_S = 2 * 24 * 3600


@pytest.mark.parametrize("repeat", range(2))
def test_shutdown_clock_save(board: Board, record_property: Callable[[str, object], None], repeat: int) -> None:
    """One clean restart with the file dated two days back.

    Args:
        board: the board under diagnosis.
        record_property: records the file's date before the restart and the clock at timesyncd's start.
        repeat: the repeat's index.
    """
    board.cleanup.callback(board.run, f"touch {_EPOCH_FILE}", check=True)
    synced = board.run("test -e /run/systemd/timesync/synchronized").returncode == 0
    record_property("synchronized_before", synced)
    board.run(f"touch -d @{int(time.time()) - _BACK_S} {_EPOCH_FILE} && sync", check=True)
    record_property("dated_before", board.run(f"stat -c %Y {_EPOCH_FILE}", check=True).text)
    board.restart()
    shown = board.run(
        "systemctl show --timestamp=unix -p ExecMainStartTimestamp -p ExecMainStartTimestampMonotonic "
        "systemd-timesyncd",
        check=True,
    ).stdout
    fields = dict(line.split("=", 1) for line in shown if "=" in line)
    started_wall = float(fields["ExecMainStartTimestamp"].lstrip("@"))
    started_mono = int(fields["ExecMainStartTimestampMonotonic"]) / 1e6
    host_at_start = time.time() - (board.uptime_s() - started_mono)
    record_property("behind_at_timesyncd_start_s", round(host_at_start - started_wall, 1))
