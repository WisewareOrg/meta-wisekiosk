"""Host suite: the rootfs the build hook produced is attributable to this commit."""

import subprocess

import just_values


def test_reproducibility_gate() -> None:
    """The build hook's rootfs names a clean, pushed HEAD (reproducibility-gate.py)."""
    image = just_values.evaluate("rootfs-file")
    result = subprocess.run(["tools/reproducibility-gate.py", "--image", image], check=False)
    assert result.returncode == 0
