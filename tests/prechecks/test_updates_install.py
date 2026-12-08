"""The target suite installs the bundle the bench kept: where it is found, and the one command that installs it."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from repo_tree import ROOT


@pytest.fixture
def kept(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Put the suite's modules on the import path and give the bench's folder, without a bundle in it.

    Args:
        monkeypatch: puts `tests/` on the import path and sets `BENCH_IMAGE_DIR`.
        tmp_path: the folder.

    Returns:
        Where the kept bundle belongs in the folder.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    import just_values

    monkeypatch.setenv("BENCH_IMAGE_DIR", str(tmp_path))
    return tmp_path / Path(just_values.evaluate("kiosk-bundle-file")).name


def place_bundle(path: Path) -> None:
    """Write a bundle at `path`.

    Args:
        path: where it goes.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


def test_a_kept_bundle_is_found_under_the_folder(kept: Path) -> None:
    """The kept bundle is the folder plus the bundle's path in the tree.

    Args:
        kept: where the bundle belongs.
    """
    from board.updates import kept_bundle

    place_bundle(kept)

    assert kept_bundle() == kept


@pytest.mark.parametrize("value", [None, ""])
def test_an_unset_or_empty_folder_is_refused_by_name(
    monkeypatch: pytest.MonkeyPatch, kept: Path, value: str | None
) -> None:
    """No folder is refused naming the variable.

    Args:
        monkeypatch: unsets or empties the variable.
        kept: where the bundle belongs, which the folder's absence makes moot.
        value: the variable's value; None unsets it.
    """
    from board.updates import kept_bundle

    if value is None:
        monkeypatch.delenv("BENCH_IMAGE_DIR")
    else:
        monkeypatch.setenv("BENCH_IMAGE_DIR", value)

    with pytest.raises(RuntimeError, match="BENCH_IMAGE_DIR"):
        kept_bundle()


def test_an_absent_bundle_is_refused_by_path(kept: Path) -> None:
    """A folder without the bundle is refused naming the path it should be at.

    Args:
        kept: where the bundle belongs.
    """
    from board.updates import kept_bundle

    with pytest.raises(RuntimeError, match=re.escape(str(kept))):
        kept_bundle()


def test_the_install_command_installs_the_kept_bundle(kept: Path) -> None:
    """The one install command is `just kiosk-install` on the board's place and the kept bundle, never a build.

    Args:
        kept: where the bundle belongs.
    """
    from board.updates import Updates

    place_bundle(kept)

    command = Updates(SimpleNamespace(place="a-place")).kept_bundle_install_command()  # type: ignore[arg-type]

    assert command == ["just", "kiosk-install", "a-place", str(kept)]
