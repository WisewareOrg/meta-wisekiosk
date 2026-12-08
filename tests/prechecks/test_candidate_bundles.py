"""The image-update tests' bundles are derived from the kept bundle the board was installed with."""

import contextlib
import re
import subprocess
import tempfile
from pathlib import Path

import pytest
from repo_tree import ROOT


def test_the_bundle_script_is_handed_the_kept_candidate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The script's last argument is a copy of the kept bundle, inside the run directory the container mounts.

    Args:
        monkeypatch: puts the suite's modules on the import path and stands in for the build container.
        tmp_path: where the run directory is made.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    monkeypatch.syspath_prepend(str(ROOT / "tests" / "target_suite"))
    import candidate_bundles
    import just_values

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    kept = tmp_path / "kept"
    bundle = kept / just_values.evaluate("kiosk-bundle-file")
    bundle.parent.mkdir(parents=True)
    bundle.write_bytes(b"kept bundle")
    monkeypatch.setenv("BENCH_IMAGE_DIR", str(kept))
    real_run = subprocess.run
    scripts = []

    def stand_in(command: list[str], **kwargs: object) -> object:
        """Run `just` for real; take any other command as the build container's script and write what it would.

        Args:
            command: the command.
            **kwargs: its keyword arguments.

        Returns:
            What `just` returns; None for the script.
        """
        if command[0] == "just":
            return real_run(command, **kwargs)
        scripts.append(command[-1])
        run_dir = Path(command[-1].split()[2])
        (run_dir / "candidate.hash").write_text("hash\n")
        return None

    monkeypatch.setattr(subprocess, "run", stand_in)

    with contextlib.ExitStack() as cleanup:
        bundles = candidate_bundles.CandidateBundles.build(cleanup, "a-commit")
        run_dir = Path(scripts[0].split()[2])
        handed = Path(scripts[0].split()[-1])

        assert handed.parent == run_dir
        assert handed.read_bytes() == b"kept bundle"
        assert bundles.candidate == bundle


def test_the_kept_bundle_is_found_under_the_folder_the_bench_hands(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The kept bundle is `BENCH_IMAGE_DIR` plus the bundle's path in the tree, and its absence is refused by name.

    Args:
        monkeypatch: puts the suite's modules on the import path and sets the folder.
        tmp_path: the folder.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    import just_values
    from board.updates import kept_bundle

    relative = just_values.evaluate("kiosk-bundle-file")
    monkeypatch.delenv("BENCH_IMAGE_DIR", raising=False)
    with pytest.raises(RuntimeError, match="BENCH_IMAGE_DIR"):
        kept_bundle()

    monkeypatch.setenv("BENCH_IMAGE_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match=re.escape(str(tmp_path / relative))):
        kept_bundle()

    (tmp_path / relative).parent.mkdir(parents=True)
    (tmp_path / relative).write_bytes(b"x")
    assert kept_bundle() == tmp_path / relative


def test_the_install_command_installs_the_kept_bundle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The one install command is `just kiosk-install` on the board's place and the kept bundle, never a build.

    Args:
        monkeypatch: puts the suite's modules on the import path and sets the folder.
        tmp_path: the folder.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    import just_values
    from board.updates import Updates

    bundle = tmp_path / just_values.evaluate("kiosk-bundle-file")
    bundle.parent.mkdir(parents=True)
    bundle.write_bytes(b"x")
    monkeypatch.setenv("BENCH_IMAGE_DIR", str(tmp_path))

    class Board:
        place = "a-place"

    assert Updates(Board()).built_image_install_command() == ["just", "kiosk-install", "a-place", str(bundle)]  # type: ignore[arg-type]
