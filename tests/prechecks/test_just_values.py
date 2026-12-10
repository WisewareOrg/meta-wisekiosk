"""`just_values` fails loudly when `just` cannot answer."""

import subprocess
from pathlib import Path

import pytest
from repo_tree import ROOT


def test_evaluate_raises_when_just_exits_nonzero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A `just` that cannot answer is "I could not tell", never an empty or default value.

    Args:
        tmp_path: where the stand-in `just` lives.
        monkeypatch: puts the stand-in first on PATH and `tests/` on the import path.
    """
    stand_in = tmp_path / "just"
    stand_in.write_text("#!/bin/sh\nexit 3\n")
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{Path('/usr/bin')}:{Path('/bin')}")
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    import just_values

    with pytest.raises(subprocess.CalledProcessError):
        just_values.evaluate("machine")


def test_recipe_parameters_raises_when_just_exits_nonzero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A `just` that cannot answer is "I could not tell", never a recipe with no parameters.

    Args:
        tmp_path: where the stand-in `just` lives.
        monkeypatch: puts the stand-in first on PATH and `tests/` on the import path.
    """
    stand_in = tmp_path / "just"
    stand_in.write_text("#!/bin/sh\nexit 3\n")
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{Path('/usr/bin')}:{Path('/bin')}")
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    import just_values

    with pytest.raises(subprocess.CalledProcessError):
        just_values.recipe_parameters("kiosk-install")
