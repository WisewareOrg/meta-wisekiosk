"""Host suite: the built rootfs names the commit it was built from."""

import subprocess
from pathlib import Path


def test_the_image_names_the_commit_it_was_built_from(rootfs: Path) -> None:
    """The rootfs's /etc/buildinfo gives this layer's commit as the checkout's HEAD, with no edit noted after it.

    Args:
        rootfs: the unpacked root filesystem.
    """
    head = subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    layers = [line.split() for line in (rootfs / "etc/buildinfo").read_text().splitlines()]

    revisions = [words[2:] for words in layers if words[:2] == ["meta-wisekiosk", "="]]
    assert [[revision.rpartition(":")[2] for revision in words] for words in revisions] == [[head]], (
        f"/etc/buildinfo gives meta-wisekiosk as {revisions}, not {head}"
    )
