"""Diagnostics: how long the board takes to have an IPv4 address again after TST029's outage, on one band.

Emulates a site that offers only the 5 GHz band: before the cut, it restricts wpa_supplicant's network
to the 5 GHz frequencies the radio supports, which it reads from the board. It then holds TST029's
outage with `Network.outage` (the machinery `Network.cut_off` uses), which reboots a board that has no
address `Outage.GIVE_UP_SECONDS` after the network returns, so a stranded board recovers by itself.

It records the rejoin time (the network's return to the first IPv4 address, from the outage record's
trace), whether the board restarted during the outage, the frequency the link is on after, the
frequencies it restricted the network to, and the outage record's lines. A restart is a recorded
outcome. It judges nothing.

The restriction lives in wpa_supplicant's memory only, and the board's cleanup restores it, so a
reboot also clears it. Outside the regression suite; run it by hand through the bench driver:

    just kiosk-diagnose <board> -k single_band_rejoin -rP
"""

import re
import time
from collections.abc import Callable

from board import Board
from board.network.outage import Outage, OutageRecord
from board.part import invalid_if

OUTAGE_SECONDS = 60
_FREQUENCY = re.compile(r"\*\s+(\d+)(?:\.\d+)?\s+MHz\s+\[\d+\]")
_FIVE_GHZ_MHZ = 5000
_LINK_FREQUENCY = re.compile(r"^\s*freq:\s*(\S+)", re.MULTILINE)


def five_ghz_frequencies(phy_lines: list[str]) -> list[int]:
    """The 5 GHz frequencies `iw phy` lists as usable, in MHz.

    Args:
        phy_lines: the lines `iw phy` printed.

    Returns:
        The frequencies at or above 5000 MHz whose line does not say disabled, ascending, without repeats.
    """
    found = (_FREQUENCY.search(line) for line in phy_lines if "disabled" not in line)
    return sorted({int(match.group(1)) for match in found if match and int(match.group(1)) >= _FIVE_GHZ_MHZ})


def rejoin_seconds(record: OutageRecord) -> float | None:
    """The seconds from the network's return to the first trace that shows an IPv4 address.

    Args:
        record: the outage record.

    Returns:
        The seconds, to the record's one-second trace; None if the record has no return or no such trace.
    """
    if record.restored is None:
        return None
    for line in record.lines:
        fields = line.split()
        if fields[:1] == ["trace"] and float(fields[1]) >= record.restored and fields[3] == "has_ipv4=1":
            return round(float(fields[1]) - record.restored, 1)
    return None


def restrict_to(board: Board, network_id: str, frequencies: list[int]) -> None:
    """Restrict the network to `frequencies`, and have the board's cleanup restore what it held.

    Args:
        board: the board under test.
        network_id: wpa_supplicant's id of the network the board is on.
        frequencies: the frequencies, in MHz, the network may use.
    """
    prior = board.run(f"wpa_cli -i wlan0 get_network {network_id} freq_list", check=True).text
    restored = "" if prior == "FAIL" else prior

    def restore() -> None:
        board.run(f"wpa_cli -i wlan0 set_network {network_id} freq_list '{restored}'", check=True)
        now = board.run(f"wpa_cli -i wlan0 get_network {network_id} freq_list", check=True).text
        assert now == restored or (not restored and now == "FAIL"), (
            f"freq_list is {now!r}, not restored to {restored!r}"
        )

    board.cleanup.callback(restore)
    wanted = " ".join(map(str, frequencies))
    board.run(f"wpa_cli -i wlan0 set_network {network_id} freq_list '{wanted}'", check=True)
    with invalid_if("the network did not take the 5 GHz restriction"):
        now = board.run(f"wpa_cli -i wlan0 get_network {network_id} freq_list", check=True).text
        assert now == wanted, f"freq_list is {now!r}, not {wanted!r}"


def test_single_band_rejoin(board: Board, record_property: Callable[[str, object], None]) -> None:
    """The time to an IPv4 address after TST029's outage, with the network restricted to 5 GHz.

    Args:
        board: the board under test.
        record_property: records the rejoin time, the restart, the link's frequency, the restriction and
            the outage record's lines.
    """
    outage = board.network.outage
    frequencies = five_ghz_frequencies(board.run("iw phy", check=True).stdout)
    with invalid_if("the radio lists no usable 5 GHz frequency"):
        assert frequencies
    network_id = board.run("wpa_cli -i wlan0 status | sed -n 's/^id=//p'", check=True).text
    with invalid_if("wpa_supplicant holds no network on wlan0"):
        assert network_id

    outage.wait_boot_complete()
    boot = board.boot_id()
    restrict_to(board, network_id, frequencies)
    cut_at = time.monotonic() + Outage.CUT_DELAY_SECONDS
    outage.schedule(OUTAGE_SECONDS)
    time.sleep(max(0.0, cut_at + OUTAGE_SECONDS - time.monotonic()))
    board.reconnect()

    restarted = board.boot_id() != boot
    record = outage.read_record()
    record_property("restricted_to_mhz", " ".join(map(str, frequencies)))
    record_property("board_restarted", restarted)
    rejoin = rejoin_seconds(record)
    record_property("rejoin_s", "none" if rejoin is None else rejoin)
    if not restarted:
        link = board.run("iw dev wlan0 link").text
        found = _LINK_FREQUENCY.search(link)
        record_property("link_freq_mhz", found.group(1) if found else "unread")
    for index, line in enumerate(record.lines):
        record_property(f"outage_record_{index:03d}", line)
