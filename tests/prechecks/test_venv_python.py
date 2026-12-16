"""The `.venv` runs the Python `mise.toml` pins."""

import platform
import tomllib

from repo_tree import ROOT


def test_the_venv_runs_the_pinned_python() -> None:
    """A `.venv` on another Python can fail to load the compiled wheels the pinned prebuilt Python loads."""
    pinned = tomllib.loads((ROOT / "mise.toml").read_text())["tools"]["python"]

    assert platform.python_version() == pinned, (
        f"the .venv runs Python {platform.python_version()}, mise.toml pins {pinned}; run `uv sync` in the checkout"
    )
