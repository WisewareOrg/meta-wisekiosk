"""The target suite installs the bundle the bench kept through `just kiosk-install`, never a recipe that builds."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from repo_tree import ROOT


@pytest.fixture
def folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Put the suite's modules on the import path and hand the suite an empty kept image folder.

    Args:
        monkeypatch: puts `tests/` on the import path and sets `BENCH_IMAGE_DIR`.
        tmp_path: the folder.

    Returns:
        The folder.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    monkeypatch.setenv("BENCH_IMAGE_DIR", str(tmp_path))
    return tmp_path


def test_the_install_command_is_kiosk_install_of_the_kept_bundle(folder: Path) -> None:
    """The one install command is `just kiosk-install` on the board's place and the kept bundle.

    Args:
        folder: the kept image folder.
    """
    from board.updates import Updates

    (folder / "any-name.raucb").write_bytes(b"x")

    command = Updates(SimpleNamespace(place="a-place")).kept_bundle_install_command()  # type: ignore[arg-type]

    assert command == ["just", "kiosk-install", "a-place", str(folder / "any-name.raucb")]
