"""Host suite: the built rootfs names the commit it was built from."""

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

import just_values
import pytest

GATE = Path(__file__).resolve().parents[2] / "tools" / "reproducibility-gate.py"


def _load_gate() -> ModuleType:
    """Load the reproducibility gate by path, since its name is not an identifier.

    Returns:
        The gate's module.
    """
    spec = importlib.util.spec_from_file_location("reproducibility_gate", GATE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_image_names_the_commit_it_was_built_from(capfd: pytest.CaptureFixture[str]) -> None:
    """The rootfs's /etc/buildinfo gives this layer's commit as the checkout's HEAD, by the gate's own check.

    Args:
        capfd: holds what the gate says about a refusal.
    """
    head = subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    image = just_values.evaluate("rootfs-file")

    refused = _load_gate().check_image(image, head)

    assert refused is False, f"the gate refused {image} as built from {head}: {capfd.readouterr().err}"
