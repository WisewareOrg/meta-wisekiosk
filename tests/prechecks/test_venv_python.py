"""The `.venv` runs the Python `mise.toml` pins."""

import platform
import tomllib

from repo_tree import ROOT


def test_the_venv_runs_the_pinned_python() -> None:
    """A `.venv` on another Python loads wheels the pinned prebuilt Python was chosen to load."""
    pinned = tomllib.loads((ROOT / "mise.toml").read_text())["tools"]["python"]

    assert platform.python_version() == pinned, (
        f"the .venv runs Python {platform.python_version()}, mise.toml pins {pinned}; run `uv sync` in the checkout"
    )
