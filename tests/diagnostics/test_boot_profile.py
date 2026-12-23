"""Diagnostics: one boot profile, captured end to end through labgrid and the host analyzer.

Reached through `just kiosk-diagnose <board> -k boot_profile -rP`. It
reports what it measures and gives no verdict on it --
meta-wisekiosk/recipes-core/kiosk-bootprof/README.md covers the limits of the data and why a
connection during the observer window below contaminates the measurement.

Outside the regression suite: this is a device procedure, not tied to a TST, and its own
on-board run is its test.
"""

import contextlib
import subprocess
import time
from pathlib import Path

import pytest
from board import Board
from board.unit import Unit
from labgrid.driver.exception import ExecutionError

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ANALYZER = _REPO_ROOT / "meta-wisekiosk" / "recipes-core" / "kiosk-bootprof" / "files" / "analyze-boot-cpu-io.py"
UNIT_SOURCE = Path(__file__).resolve().parent / "kiosk-bootprofile.service"

# The script's own defaults.
OUTPUT_DIR = "local"
WAIT_SECONDS = 180

_UNIT_NAME = "kiosk-bootprofile.service"
_ENABLE_LINK = f"/etc/systemd/system/sysinit.target.wants/{_UNIT_NAME}"
_RETRY_ATTEMPTS = 6
_RETRY_INTERVAL_SECONDS = 20
_CLEANUP_BOUND_SECONDS = 60
_CLEANUP_POLL_SECONDS = 5


def _boot_id(board: Board) -> str:
    """Read the board's current boot id.

    Args:
        board: the board under test.

    Returns:
        The boot id.
    """
    output = board.run("cat /proc/sys/kernel/random/boot_id", timeout=None, check=True).output
    assert output, "empty boot id -- refusing to run blind"
    return output


def test_boot_profile(request: pytest.FixtureRequest, board: Board) -> None:
    """Capture one boot profile end to end, leaving the board as it was found.

    Arms the sampler, reboots, waits out the observer window, pulls the samples and the
    matching journal, and runs the analyzer. The unit removes itself when the sampler stops, and the
    board's cleanup removes it whatever happens; the finalizer below fails the run if the unit did not
    remove itself.

    Args:
        request: registers the board's cleanup.
        board: the board under test, profiled across one reboot.
    """
    outdir = Path(OUTPUT_DIR)
    outdir.mkdir(parents=True, exist_ok=True)

    state = {"rebooted": False}

    def _cleanup() -> None:
        """Fail the run if the unit did not remove itself after the reboot.

        Before the reboot there is nothing to check: the board's cleanup removes the unit. After it, the
        unit's own `ExecStopPost=` is expected to have removed everything; this polls up to
        `_CLEANUP_BOUND_SECONDS` for that, and otherwise names the leftovers and fails, leaving their
        removal to the board's cleanup.
        """
        if not state["rebooted"]:
            return

        unit_file = Unit(board, _UNIT_NAME).path
        deadline = time.monotonic() + _CLEANUP_BOUND_SECONDS
        leftover = []
        while True:
            board.connect()
            active_out = board.run(f"systemctl is-active {_UNIT_NAME}", timeout=None).stdout
            rc_unit = board.run(f"test -e {unit_file}", timeout=None).returncode
            rc_link = board.run(f"test -e {_ENABLE_LINK}", timeout=None).returncode
            leftover = []
            if "".join(active_out).strip() == "active":
                leftover.append(f"{_UNIT_NAME} still active")
            if rc_unit == 0:
                leftover.append(unit_file)
            if rc_link == 0:
                leftover.append(_ENABLE_LINK)
            if not leftover:
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(_CLEANUP_POLL_SECONDS)

        pytest.fail(f"board was not clean after the profile run: {', '.join(leftover)}")

    request.addfinalizer(_cleanup)

    # 1. Record the boot id.
    boot_before = _boot_id(board)

    # 2. Arm: the image carries the binary; install the unit, which removes itself when the sampler stops.
    assert board.run("command -v kiosk-bootprof", timeout=None).returncode == 0, (
        "kiosk-bootprof is not on the board's PATH (`command -v kiosk-bootprof` returned non-zero)."
    )
    unit = Unit(board, _UNIT_NAME)
    unit.install(f"{UNIT_SOURCE.read_text()}\n[Service]\nExecStopPost=/bin/sh -c '{unit.removal}'\n")
    assert board.run(f"test -e {_ENABLE_LINK}", timeout=None).returncode == 0, (
        f"{_ENABLE_LINK} was not created by installing {_UNIT_NAME}"
    )

    # 3. Reboot, then disconnect for the whole observer window.
    with contextlib.suppress(ExecutionError, subprocess.TimeoutExpired):
        board.run("systemctl reboot", timeout=10)
    board.disconnect()
    state["rebooted"] = True
    time.sleep(WAIT_SECONDS)

    # 4. Reconnect; a failed activation counts as still the old boot.
    boot_after = None
    sample_remote = None
    for _attempt in range(_RETRY_ATTEMPTS):
        try:
            board.connect()
        except Exception:  # unreachable is "still the old boot", not a failure
            time.sleep(_RETRY_INTERVAL_SECONDS)
            continue
        boot_after = _boot_id(board)
        if boot_after == boot_before:
            time.sleep(_RETRY_INTERVAL_SECONDS)
            continue
        candidate = f"/data/boot-cpu-io.{boot_after}.txt"
        if board.run(f"test -f {candidate}", timeout=None).returncode == 0:
            sample_remote = candidate
            break
        time.sleep(_RETRY_INTERVAL_SECONDS)
    assert sample_remote is not None, (
        f"no /data/boot-cpu-io.{boot_after}.txt appeared -- a sample from an earlier boot is not a profile of this one"
    )

    assert boot_after is not None, "a sample is found only on a boot that was read"

    # 5. Fetch the samples and the matching journal.
    stem = f"boot-cpu-io.{boot_after}"
    board.get(sample_remote, str(outdir / f"{stem}.txt"))
    journal_id = boot_after.replace("-", "")
    journal = board.run(f"journalctl -b {journal_id} -o short-monotonic", timeout=None)
    assert journal.returncode == 0, (
        f"journalctl -b {journal_id} failed (rc {journal.returncode}): {chr(10).join(journal.stderr)}"
    )
    journal_text = "\n".join(journal.stdout)
    assert journal_text.strip(), f"journal for boot {journal_id} is empty"
    (outdir / f"{stem}.journal.txt").write_text(journal_text + "\n")

    # 6. Analyze on the host.
    result = subprocess.run(
        ["python3", str(ANALYZER), str(outdir / f"{stem}.txt")],
        check=True,
        capture_output=True,
        text=True,
    )
    print(result.stdout)
