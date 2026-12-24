"""Diagnostics: one kernel crash, as TST004<!-- Kernel crash --> makes, and the WiFi chip's lines after it.

Records the seconds until the instance was back and, for each boot after the crash, that boot's brcmf kernel lines
and the recovery's (`kiosk-wifi-reload`) lines, as `journalctl -o short-monotonic` prints them. It judges nothing.

    just kiosk-diagnose <board> -k wifi_crash_restart -rP
"""

import json
from collections.abc import Callable

from board import Board

_BOOTS = "journalctl --list-boots -o json"
_BOOT_LINES = (
    "journalctl -b {boot} -o short-monotonic --no-pager -q _TRANSPORT=kernel + SYSLOG_IDENTIFIER=kiosk-wifi-reload"
)
_CHIP_MARKERS = ("brcmf", "kiosk-wifi-reload")


def test_wifi_crash_restart(board: Board, record_property: Callable[[str, object], None]) -> None:
    """Crash-restart the board once, then record when the instance was back and each later boot's chip lines.

    Args:
        board: the board under test.
        record_property: records the seconds until the instance was back and the chip lines.
    """
    # the journal lists boot ids as 32 characters, without dashes
    crashed = board.boot_id().replace("-", "")

    since = board.crash_kernel()
    back_s = board.seconds_until(board.app.is_up, since=since)

    boots = [boot["boot_id"] for boot in json.loads("\n".join(board.run(_BOOTS, check=True).stdout))]
    assert crashed in boots, f"the journal does not list the crashed boot {crashed}: {boots}"
    lines = []
    for number, boot in enumerate(boots[boots.index(crashed) + 1 :], start=1):
        journal = board.run(_BOOT_LINES.format(boot=boot), check=True, timeout=60).stdout
        lines += [f"boot +{number}", *(line for line in journal if any(marker in line for marker in _CHIP_MARKERS))]

    record_property("back_s", back_s)
    record_property("chip_lines", lines)
