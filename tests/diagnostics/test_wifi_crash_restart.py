"""Diagnostics: one kernel crash, as TST004<!-- Kernel crash --> makes, and the WiFi chip's lines after it.

Records the seconds until the instance was back and, for each boot after the crash, that boot's brcmf kernel lines
and the recovery's (`kiosk-wifi-reload`) lines, as `journalctl -o short-monotonic` prints them. It judges nothing.

    just kiosk-diagnose <board> -k wifi_crash_restart -rP
"""

from collections.abc import Callable

from board import Board

# each boot after {boot}, from +1, until the journal holds no later one
_CHIP_LINES = (
    'n=1; while journalctl -b {boot}+$n -n 0 -q >/dev/null 2>&1; do echo "boot +$n"; '
    "journalctl -b {boot}+$n -o short-monotonic --no-pager -q _TRANSPORT=kernel + SYSLOG_IDENTIFIER=kiosk-wifi-reload"
    " | grep -e brcmf -e kiosk-wifi-reload; n=$((n + 1)); done; true"
)


def test_wifi_crash_restart(board: Board, record_property: Callable[[str, object], None]) -> None:
    """Crash-restart the board once, then record when the instance was back and each later boot's chip lines.

    Args:
        board: the board under test.
        record_property: records the seconds until the instance was back and the chip lines.
    """
    # journalctl's ID+offset form takes the 32-character id, without dashes
    crashed = board.boot_id().replace("-", "")

    since = board.crash_kernel()
    back_s = board.seconds_until(board.app.is_up, since=since)
    lines = board.run(_CHIP_LINES.format(boot=crashed), check=True, timeout=60).stdout

    record_property("back_s", back_s)
    record_property("chip_lines", lines)
