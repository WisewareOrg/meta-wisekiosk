"""Host suite: the built rootfs names the commit it was built from."""

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

import just_values
import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
GATE = TOOLS / "reproducibility-gate.py"


def _load_gate(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the reproducibility gate by path, since its name is not an identifier, with `tools/` importable.

    Args:
        monkeypatch: puts `tools/` on `sys.path` for the gate's `import toolkit` and restores it afterwards.

    Returns:
        The gate's module.
    """
    monkeypatch.syspath_prepend(str(TOOLS))
    spec = importlib.util.spec_from_file_location("reproducibility_gate", GATE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_image_names_the_commit_it_was_built_from(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rootfs's /etc/buildinfo gives this layer's commit as the checkout's HEAD, by the gate's own check.

    Args:
        capfd: holds what the gate says about a refusal.
        monkeypatch: makes `tools/` importable for the gate.
    """
    head = subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    image = just_values.evaluate("rootfs-file")

    refused = _load_gate(monkeypatch).check_image(image, head)

    assert refused is False, f"the gate refused {image} as built from {head}: {capfd.readouterr().err}"
