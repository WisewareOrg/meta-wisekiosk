"""Diagnostics: a reset mid-install lands the board's pstore in that install's own output.

Runs `just kiosk-install` of the bench's image against the board and crashes it with sysrq once rauc
reports it is writing the slot, then checks that the same output carries the armed recorders, the reset,
and the board's pstore read back after it.

Outside the regression suite: it crashes the board on purpose, so it runs only when asked,
through the bench driver:

    bench test --board <board> <ref> -- tests/diagnostics -k install_reset_capture -rP
"""

import re
import subprocess
from pathlib import Path

from board import Board

RAUC_TAG = "rauc["
SLOT_WRITE = "writing data to device"
ARMED = re.compile(r"\[arm\] armed: record_ftrace=1 filter_entries=\d+ watchdog_thresh=1 softlockup_panic=1$")
SEED = "echo c > /proc/sysrq-trigger"


def test_install_reset_capture(board: Board, bench_image: Path) -> None:
    """A crash mid-install leaves the panic and the ftrace ring in the install's output.

    The crashed install never activates the slot it was writing, so the board comes back
    on the slot it booted from before.

    Args:
        board: the board under test, crashed mid-install.
        bench_image: the bench's image for the commit under test.
    """
    slot_before = board.updates.rauc_status()["booted"]

    install = subprocess.Popen(
        board.updates.kept_bundle_install_command(bench_image),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    lines = []
    seeded = False
    for line in install.stdout:
        print(line, end="")
        lines.append(line.rstrip("\n"))
        if not seeded and RAUC_TAG in line and SLOT_WRITE in line:
            # its own ssh, apart from the SSHDriver
            subprocess.Popen(
                [*board.fresh_ssh_argv(*Board.FAULT_SSH_OPTIONS), SEED],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
            )
            seeded = True
    rc = install.wait()
    output = "\n".join(lines)
    pstore = [line for line in lines if " [pstore] " in line]

    assert any(ARMED.search(line) for line in lines), "the recorders did not all report armed"
    assert seeded, "rauc never reported writing the slot -- nothing was seeded"
    assert rc != 0, "the install succeeded -- the seeded crash did not land mid-install"
    assert "board reset during install" in output, "the reset was not detected"
    assert any(line.endswith("== /sys/fs/pstore/dmesg-ramoops-0") for line in pstore), (
        "no dmesg-ramoops record in the read-back"
    )
    assert any("sysrq triggered crash" in line for line in pstore), "the read-back does not carry the seeded panic"
    assert any(line.endswith("== /sys/fs/pstore/ftrace-ramoops-0") for line in pstore), (
        "no ftrace-ramoops record in the read-back"
    )

    board.disconnect()
    board.connect()
    assert board.updates.rauc_status()["booted"] == slot_before, "the board did not come back on its own slot"
