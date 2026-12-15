"""Diagnostics: where the time goes between TST029's network returning and the board being back.

Cuts the board off as TST029 does, with `iw event` logging each auth and association attempt and its
status, then keeps `outage.sh`'s per-second record, which TST029's cleanup deletes: after the restore
(`t0`), each trace holds wpa_supplicant's state and whether wlan0 has an IPv4 address, so the wait
splits into rejoining Wi-Fi (state short of COMPLETED) and getting an address (COMPLETED, no address).
It records the remote shell's return the way TST029 reads it, and judges nothing.

Runs by hand on a running board, through the bench driver:

    just kiosk-diagnose <board> -k outage_trace -rP
"""

from collections.abc import Callable

import pytest
from board import Board

# repeats per run; TST029's slow returns on the slower board came in about two runs of three
_REPEATS = 3
# nl80211's events with frame detail through the outage: each auth and association attempt and its status
_EVENTS = "/tmp/outage-iw-events.log"


def _first_after(lines: list[str], t0: float, test: Callable[[list[str]], bool]) -> float | None:
    """Seconds from `t0` to the first trace at or after it that passes `test`; None if none does."""
    for line in lines:
        fields = line.split()
        if fields[:1] == ["trace"] and float(fields[1]) >= t0 and test(fields):
            return round(float(fields[1]) - t0, 1)
    return None


@pytest.mark.parametrize(
    ("power_save", "repeat"), [(arm, n) for n in range(_REPEATS) for arm in ("on", "off")], ids=str
)
def test_outage_trace(
    board: Board, record_property: Callable[[str, object], None], power_save: str, repeat: int
) -> None:
    """One 60 s outage; the record's traces after the restore, and the times read from them.

    The arms interleave Wi-Fi power save on and off, so the board's drift falls on both.

    Args:
        board: the board under diagnosis.
        record_property: records the shell's return, the record's lines, and the two split times.
        power_save: wlan0's power save through the outage, `on` or `off`; set, then read back.
        repeat: the repeat's index.
    """
    board.cleanup.callback(board.run, "iw dev wlan0 set power_save on")
    board.run(f"iw dev wlan0 set power_save {power_save}", check=True)
    landed = board.run("iw dev wlan0 get power_save", check=True).stdout[0]
    record_property("power_save", landed)
    assert landed == f"Power save: {power_save}", f"power save did not land: {landed}"
    pid = board.run(f"iw event -t -f > {_EVENTS} 2>&1 & echo $!", check=True).stdout[0]
    board.cleanup.callback(board.run, f"kill {pid}; rm -f {_EVENTS}")
    since = board.network.cut_off(seconds=60)
    record_property("shell_back_s", board.seconds_until(board.opens_a_shell, since=since))
    record_property("power_save_after", board.run("iw dev wlan0 get power_save", check=True).stdout[0])
    record = board.network.outage.read_record()
    assert record.restored is not None, f"no t0 in the record: {record.lines}"
    t0 = record.restored
    record_property("lines", "\n".join(record.lines))
    record_property("wifi_joined_s", _first_after(record.lines, t0, lambda f: f[2] == "COMPLETED"))
    record_property("address_s", _first_after(record.lines, t0, lambda f: f[3] == "has_ipv4=1"))
    record_property("iw_events", "\n".join(board.run(f"cat {_EVENTS}", check=True).stdout))
    record_property(
        "states_after_t0",
        " ".join(f[2] for f in (line.split() for line in record.lines) if f[:1] == ["trace"] and float(f[1]) >= t0),
    )
