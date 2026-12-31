"""Host suite: the built rootfs names the commit it was built from."""

import subprocess
from pathlib import Path


def test_the_image_names_the_commit_it_was_built_from(rootfs: Path) -> None:
    """The rootfs's /etc/buildinfo line for this layer ends with the checkout's HEAD; an edited tree's ends with a note.

    Args:
        rootfs: the unpacked root filesystem.
    """
    head = subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    lines = (rootfs / "etc/buildinfo").read_text().splitlines()

    (layer,) = [line for line in lines if line.startswith("meta-wisekiosk ")]
    assert layer.endswith(f":{head}"), f"/etc/buildinfo says {layer!r}, not commit {head}"
