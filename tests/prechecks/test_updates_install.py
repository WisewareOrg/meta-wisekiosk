"""The target suite installs the bundle the bench kept: where it is found, and the one command that installs it."""

import re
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


def test_the_one_bundle_in_the_folder_is_found_whatever_its_name(folder: Path) -> None:
    """The kept bundle is the folder's single `.raucb`, never a name this layer spells.

    Args:
        folder: the kept image folder.
    """
    from board.updates import kept_bundle

    (folder / "any-name.raucb").write_bytes(b"x")
    (folder / "other-file.txt").write_bytes(b"x")

    assert kept_bundle() == folder / "any-name.raucb"


@pytest.mark.parametrize("value", [None, ""])
def test_an_unset_or_empty_folder_is_refused_by_name(
    monkeypatch: pytest.MonkeyPatch, folder: Path, value: str | None
) -> None:
    """No folder is refused naming the variable.

    Args:
        monkeypatch: unsets or empties the variable.
        folder: the kept image folder, which the variable no longer names.
        value: the variable's value; None unsets it.
    """
    from board.updates import kept_bundle

    if value is None:
        monkeypatch.delenv("BENCH_IMAGE_DIR")
    else:
        monkeypatch.setenv("BENCH_IMAGE_DIR", value)

    with pytest.raises(RuntimeError, match="BENCH_IMAGE_DIR"):
        kept_bundle()


def test_a_folder_without_a_bundle_is_refused_by_path(folder: Path) -> None:
    """A folder with no `.raucb` is refused naming the folder.

    Args:
        folder: the kept image folder.
    """
    from board.updates import kept_bundle

    with pytest.raises(RuntimeError, match=re.escape(str(folder))):
        kept_bundle()


def test_a_folder_with_two_bundles_is_refused_naming_both(folder: Path) -> None:
    """Two `.raucb` files make the choice ambiguous, so neither is taken.

    Args:
        folder: the kept image folder.
    """
    from board.updates import kept_bundle

    (folder / "a.raucb").write_bytes(b"x")
    (folder / "b.raucb").write_bytes(b"x")

    with pytest.raises(RuntimeError, match=r"a\.raucb.*b\.raucb"):
        kept_bundle()


def test_the_install_command_is_kiosk_install_of_the_kept_bundle(folder: Path) -> None:
    """The one install command is `just kiosk-install` on the board's place and the kept bundle.

    Args:
        folder: the kept image folder.
    """
    from board.updates import Updates

    (folder / "any-name.raucb").write_bytes(b"x")

    command = Updates(SimpleNamespace(place="a-place")).kept_bundle_install_command()  # type: ignore[arg-type]

    assert command == ["just", "kiosk-install", "a-place", str(folder / "any-name.raucb")]
