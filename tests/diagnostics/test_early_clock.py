"""Diagnostics: whether PID 1 starts a boot's clock from a saved clock on the root filesystem.

systemd's PID 1 advances the clock at its start, before journald writes anything, to the newer of its
built-in epoch and the modification time of `/usr/lib/clock-epoch`, and says so in the kernel log. The
image ships no `/usr/lib/clock-epoch`, and timesyncd keeps its saved clock on `/data`, which PID 1 does
not read, so the root filesystem holds no recent time. Each arm restarts the board with that file
absent, or present and dated now, and records PID 1's clock lines and how far the boot's start, as the
clock then read it, is from the host's. It judges nothing.

Runs by hand on a running board, through the bench driver:

    just kiosk-diagnose <board> -k early_clock -rP
"""

import time
from collections.abc import Callable

import pytest
from board import Board

_CLOCK = "/usr/lib/clock-epoch"
# PID 1's lines on setting the clock at its start, as systemd 255 words them
_PID1_CLOCK = r"systemd\[1\]: .*([Ss]ystem time|clock)"


@pytest.mark.parametrize("arm", ["absent", "present", "absent", "present"], ids=lambda a: a)
def test_early_clock(board: Board, record_property: Callable[[str, object], None], arm: str) -> None:
    """Restart with the saved clock absent from the root filesystem, or present and dated now.

    Args:
        board: the board under diagnosis.
        record_property: records the arm, PID 1's clock lines, and the boot's start offset from the host.
        arm: `absent` or `present`.
    """
    existed = board.run(f"test -e {_CLOCK}").returncode == 0
    if existed:
        board.cleanup.callback(board.run, f"cp -p /tmp/early-clock.saved {_CLOCK}", check=True)
        board.run(f"cp -p {_CLOCK} /tmp/early-clock.saved", check=True)
    else:
        board.cleanup.callback(board.run, f"rm -f {_CLOCK}", check=True)
    if arm == "present":
        board.run(f"mkdir -p {_CLOCK.rsplit('/', 1)[0]} && touch {_CLOCK} && sync", check=True)
    else:
        board.run(f"rm -f {_CLOCK} && sync", check=True)
    landed = board.run(f"stat -c '%y %n' {_CLOCK} 2>&1 || true", check=True).stdout
    record_property("arm", arm)
    record_property("clock_file_before_restart", "\n".join(landed))

    board.restart()
    lines = board.run(f"dmesg | grep -E '{_PID1_CLOCK}' || true", check=True).stdout
    record_property("pid1_clock_lines", "\n".join(lines))
    uptime_s = float(board.run("cut -d' ' -f1 /proc/uptime", check=True).stdout[0])
    oldest = board.run(
        "journalctl -b -o export --no-pager -q | grep -m2 -E '^(__REALTIME|__MONOTONIC)_TIMESTAMP='", check=True
    ).stdout
    fields = dict(line.split("=", 1) for line in oldest)
    boot_by_clock = (int(fields["__REALTIME_TIMESTAMP"]) - int(fields["__MONOTONIC_TIMESTAMP"])) / 1e6
    boot_by_host = time.time() - uptime_s
    record_property("oldest_entry_monotonic_s", int(fields["__MONOTONIC_TIMESTAMP"]) / 1e6)
    record_property("boot_start_offset_s", round(boot_by_clock - boot_by_host, 1))
