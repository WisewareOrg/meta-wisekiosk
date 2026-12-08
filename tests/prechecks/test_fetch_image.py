"""`just _fetch-image` keeps the build's identity: a fetched link name resolves to the timestamped file."""

import subprocess
from pathlib import Path

from repo_tree import ROOT

IMAGE_LINK = "core-image-base-testboard.rootfs.wic.bz2"
ROOTFS_LINK = "core-image-base-testboard.rootfs.ext4"
BUILDS = {
    IMAGE_LINK: ("core-image-base-testboard.rootfs-20261207053254.wic.bz2", b"image bytes"),
    ROOTFS_LINK: ("core-image-base-testboard.rootfs-20261207053254.ext4", b"rootfs bytes"),
}


def test_the_fetched_link_names_resolve_to_the_timestamped_files(tmp_path: Path) -> None:
    """Each fetched link name resolves to the source link's target's name and contents; no earlier build remains.

    Args:
        tmp_path: holds the scratch deploy directory and the fetch destination.
    """
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    for link, (target, contents) in BUILDS.items():
        (deploy / target).write_bytes(contents)
        (deploy / link).symlink_to(target)
    fetched = tmp_path / "fetched"
    fetched.mkdir()
    stale = fetched / "core-image-base-testboard.rootfs-20250101000000.wic.bz2"
    stale.write_bytes(b"an earlier build")

    subprocess.run(
        [
            "just",
            "--no-deps",
            "--set",
            "wic-file",
            str(deploy / IMAGE_LINK),
            "--set",
            "rootfs-file",
            str(deploy / ROOTFS_LINK),
            "_fetch-image",
            str(fetched),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )

    for link, (target, contents) in BUILDS.items():
        resolved = (fetched / link).resolve()
        assert resolved.name == target
        assert resolved.read_bytes() == contents
    assert not stale.exists()
