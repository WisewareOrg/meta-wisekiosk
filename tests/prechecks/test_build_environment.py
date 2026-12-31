"""Every image the build environment is made from is named by digest."""

import re

from repo_tree import ROOT

DOCKERFILE = ROOT / "build-env" / "Dockerfile"


def test_every_base_image_is_named_by_digest() -> None:
    """A tag can be moved to another image, which would change the environment with no commit here.

    A stage may also build on, or copy from, an earlier stage of the same file by name.
    """
    text = DOCKERFILE.read_text()
    stages = set(re.findall(r"^FROM\s.*\sAS\s+(\S+)$", text, re.MULTILINE))
    named = re.findall(r"^FROM\s+(\S+)", text, re.MULTILINE) + re.findall(r"--from=(\S+)", text)

    floating = [image for image in named if image not in stages and not re.search(r"@sha256:[0-9a-f]{64}$", image)]

    assert named, f"{DOCKERFILE} names no image"
    assert not floating, f"named by tag alone: {floating}"
