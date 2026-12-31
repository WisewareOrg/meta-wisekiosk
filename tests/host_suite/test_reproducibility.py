"""Host suite: the built rootfs names the commit it was built from."""

import subprocess

import just_values


def test_the_image_names_the_commit_it_was_built_from() -> None:
    """The rootfs's /etc/buildinfo gives this layer's commit as the checkout's HEAD."""
    head = subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    image = just_values.evaluate("rootfs-file")
    info = subprocess.run(
        ["debugfs", "-R", "cat /etc/buildinfo", image], check=True, capture_output=True, text=True
    ).stdout
    built = [line.split()[2] for line in info.splitlines() if line.split()[:2] == ["meta-wisekiosk", "="]]
    assert [entry.rpartition(":")[2] for entry in built] == [head]
