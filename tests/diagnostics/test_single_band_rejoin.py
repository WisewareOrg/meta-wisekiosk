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

`test_single_band_reset_rejoin` goes on from the stranded board: a unit on the board waits
`STRANDING_WINDOW_SECONDS` after the network's return, and a board still without an address gets one
reset, `restart_wpa_supplicant` or `reload_driver`, each selectable alone:

    just kiosk-diagnose <board> -k "single_band_reset_rejoin and restart_wpa_supplicant" -rP
    just kiosk-diagnose <board> -k "single_band_reset_rejoin and reload_driver" -rP
"""

import contextlib
import re
import shlex
import time
from collections.abc import Callable

import pytest
from board import Board
from board.network.outage import Outage, OutageRecord
from board.part import invalid_if

OUTAGE_SECONDS = 60
STRANDING_WINDOW_SECONDS = 90
_RESET_UNIT = "test-reset"
_RESET_RECORD = "/tmp/test-reset.record"
_RESET_CONF = "/tmp/test-reset-wpa.conf"
_RESET_WPA_UNIT = "test-reset-wpa"
_RESET_HEADER = f"""
rec={_RESET_RECORD}
up() {{ cut -d' ' -f1 /proc/uptime; }}
rm -f $rec
if ip -4 -o addr show dev wlan0 | grep -q inet; then
    echo "stranded 0" > $rec
    echo done >> $rec
    exit 0
fi
echo "stranded 1" > $rec
echo "reset_at $(up)" >> $rec
"""
_RESTRICTED_START = f"""
sed "/network={{/a freq_list=$freqs" /boot/config/wpa_supplicant.conf > {_RESET_CONF}
systemd-run --unit={_RESET_WPA_UNIT} -p Type=forking wpa_supplicant -i wlan0 -B -c {_RESET_CONF}
echo "start_restricted $?" >> $rec
"""
_RESET_LEVELS = {
    "restart_wpa_supplicant": """
systemctl stop wpa_supplicant
echo "stop $?" >> $rec
"""
    + _RESTRICTED_START,
    "reload_driver": """
mods=$(lsmod | awk '$1 ~ /^brcmfmac_/ {print $1}')
echo "modules brcmfmac $mods" >> $rec
systemctl stop wpa_supplicant
echo "stop $?" >> $rec
for m in $mods; do modprobe -r $m; echo "unload_$m $?" >> $rec; done
modprobe -r brcmfmac
echo "unload_brcmfmac $?" >> $rec
modprobe brcmfmac
echo "load_brcmfmac $?" >> $rec
for m in $mods; do modprobe $m; echo "load_$m $?" >> $rec; done
"""
    + _RESTRICTED_START,
}
_RESET_FOOTER = "echo done >> $rec\n"
_FREQUENCY = re.compile(r"\*\s+(\d+)(?:\.\d+)?\s+MHz\s+\[\d+\]")
_FIVE_GHZ_MHZ = 5000
_LINK_FREQUENCY = re.compile(r"^\s*freq:\s*(\S+)", re.MULTILINE)
assert STRANDING_WINDOW_SECONDS < Outage.GIVE_UP_SECONDS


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


def first_address_after(record: OutageRecord, uptime: float) -> float | None:
    """The uptime of the first trace at or after `uptime` that shows an IPv4 address.

    Args:
        record: the outage record.
        uptime: the board uptime to count from.

    Returns:
        The trace's uptime; None if there is none.
    """
    for line in record.lines:
        fields = line.split()
        if fields[:1] == ["trace"] and float(fields[1]) >= uptime and fields[3] == "has_ipv4=1":
            return float(fields[1])
    return None


@pytest.mark.parametrize("level", _RESET_LEVELS)
def test_single_band_reset_rejoin(board: Board, record_property: Callable[[str, object], None], level: str) -> None:
    """Whether, and how fast, a driver or supplicant reset gets a board stranded on 5 GHz an address back.

    A unit scheduled on the board, so it needs no connection to the board, waits out the stranding window
    from the network's return. If the board then has no IPv4 address, it applies the reset `level` names:
    `restart_wpa_supplicant`, or `reload_driver` (the brcmfmac modules, which reloads the radio's
    firmware). Either way wpa_supplicant then runs from a /tmp copy of the shipped config whose network
    block carries the 5 GHz `freq_list`; the cleanup restarts the image's own unit.
    The unit's record and the outage record are read once the board answers.
    A board the reset does not recover is restarted by the outage script.

    Args:
        board: the board under test.
        record_property: records whether the board was stranded, the reset, the time to an address after
            it, the restart, the frequencies the network is restricted to after it, and both records.
        level: the reset applied to a stranded board.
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
    script = f"freqs='{' '.join(map(str, frequencies))}'" + _RESET_HEADER + _RESET_LEVELS[level] + _RESET_FOOTER
    board.cleanup.callback(board.run, f"rm -f {_RESET_RECORD} {_RESET_CONF}")
    board.cleanup.callback(
        board.run,
        f"systemctl stop {_RESET_WPA_UNIT}.service; systemctl reset-failed {_RESET_WPA_UNIT}.service; "
        "systemctl restart wpa_supplicant",
    )
    board.run_later(
        _RESET_UNIT,
        Outage.CUT_DELAY_SECONDS + OUTAGE_SECONDS + STRANDING_WINDOW_SECONDS,
        f"/bin/sh -c {shlex.quote(script)}",
    )
    cut_at = time.monotonic() + Outage.CUT_DELAY_SECONDS
    outage.schedule(OUTAGE_SECONDS)
    time.sleep(max(0.0, cut_at + OUTAGE_SECONDS - time.monotonic()))
    board.reconnect()

    restarted = board.boot_id() != boot
    if not restarted:
        with contextlib.suppress(AssertionError):
            board.seconds_until(lambda: board.run(f"grep -qx done {_RESET_RECORD}").returncode == 0)
        board.reconnect()
        restarted = board.boot_id() != boot
    reset_record = board.run(f"cat {_RESET_RECORD} 2>/dev/null || true", check=True).stdout
    record = outage.read_record()
    fields = {line.split()[0]: line.split()[1:] for line in reset_record if line.split()}
    stranded = fields.get("stranded", ["unread"])[0]
    record_property("restricted_to_mhz", " ".join(map(str, frequencies)))
    record_property("reset", level)
    record_property("board_restarted", restarted)
    record_property("stranded", {"1": True, "0": False}.get(stranded, stranded))
    reset_at = float(fields["reset_at"][0]) if "reset_at" in fields else None
    rejoined = None if reset_at is None else first_address_after(record, reset_at)
    record_property("rejoin_after_reset_s", "none" if rejoined is None else round(rejoined - reset_at, 1))
    if reset_at is not None and record.restored is not None:
        record_property("stranded_for_s", round(reset_at - record.restored, 1))
    if not restarted:
        after = board.run(f"wpa_cli -i wlan0 get_network {network_id} freq_list")
        record_property("freq_list_after_reset_mhz", after.text if after.returncode == 0 else "unread")
        found = _LINK_FREQUENCY.search(board.run("iw dev wlan0 link").text)
        record_property("link_freq_mhz", found.group(1) if found else "unread")
    for index, line in enumerate(reset_record):
        record_property(f"reset_record_{index:03d}", line)
    for index, line in enumerate(record.lines):
        record_property(f"outage_record_{index:03d}", line)
