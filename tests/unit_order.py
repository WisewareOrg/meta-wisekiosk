"""A unit's ordering, read from an unpacked root filesystem as systemd reads it."""

import subprocess
from pathlib import Path


def ordered_before(rootfs: Path, unit: str) -> list[str]:
    """Read the units a system unit is ordered before, from its file and every drop-in.

    `systemd-analyze cat-config` prints the file and its drop-ins in the order systemd applies them; an empty
    `Before=` clears the list, as it does for systemd.

    Args:
        rootfs: the unpacked root filesystem.
        unit: the unit's file name.

    Returns:
        The unit names its `[Unit]` section's `Before=` lines leave; empty when the image has no such unit.
    """
    config = subprocess.run(
        ["systemd-analyze", f"--root={rootfs}", "cat-config", f"systemd/system/{unit}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    section, before = "", []
    for line in (raw.strip() for raw in config.splitlines()):
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("["):
            section = line
        elif section == "[Unit]" and line.partition("=")[0].strip() == "Before":
            names = line.partition("=")[2].split()
            before = [*before, *names] if names else []
    return before
