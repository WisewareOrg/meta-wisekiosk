"""Host suite: the rootfs the build hook produced is attributable to this commit."""

import subprocess

import just_values


def test_reproducibility_gate():
    """The build hook's rootfs names a clean, pushed HEAD (reproducibility-gate.sh)."""
    image = just_values.evaluate("rootfs-file")
    result = subprocess.run(["tools/reproducibility-gate.sh", "--image", image], check=False)
    assert result.returncode == 0
