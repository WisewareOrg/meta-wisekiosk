"""The image-update tests' bundles are derived from the bench's image the board was installed with."""

import contextlib
import subprocess
import tempfile
from pathlib import Path
from typing import Any, NamedTuple, cast

import pytest
from repo_tree import ROOT


class _Handed(NamedTuple):
    """What the bundle script was handed.

    Attributes:
        run_dir: the run directory the container mounts.
        image: the image path, the script's last argument.
        image_bytes: what the image held when the script ran.
    """

    run_dir: Path
    image: Path
    image_bytes: bytes


def test_the_bundle_script_is_handed_the_bench_image(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The script's last argument is a copy of the bench's image, inside the run directory the container mounts.

    The candidate bundle stays the original.

    Args:
        monkeypatch: puts the suite's modules on the import path and stands in for the build container.
        tmp_path: where the run directory is made.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    monkeypatch.syspath_prepend(str(ROOT / "tests" / "target_suite"))
    from target_suite import candidate_bundles

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    bundle = tmp_path / "any-name.raucb"
    bundle.write_bytes(b"bench image")
    real_run = subprocess.run
    handed: list[_Handed] = []

    def stand_in(command: list[str], **kwargs: object) -> object:
        """Run `just` for real; take any other command as the build container's script and record what it sees.

        Args:
            command: the command.
            **kwargs: its keyword arguments.

        Returns:
            What `just` returns; None for the script.
        """
        if command[0] == "just":
            return real_run(command, **cast("dict[str, Any]", kwargs))
        _, _, run_dir, *_, image = command[-1].split()
        handed.append(_Handed(Path(run_dir), Path(image), Path(image).read_bytes()))
        (Path(run_dir) / "candidate.hash").write_text("hash\n")
        return None

    monkeypatch.setattr(subprocess, "run", stand_in)

    with contextlib.ExitStack() as cleanup:
        bundles = candidate_bundles.CandidateBundles.build(cleanup, "a-commit", bundle)

    (seen,) = handed
    assert seen.image.parent == seen.run_dir, (
        f"the script was handed {seen.image}, outside the run directory {seen.run_dir}"
    )
    assert seen.image_bytes == b"bench image", (
        f"the script was handed a copy holding {seen.image_bytes!r}, not the bench image"
    )
    assert bundles.candidate == bundle, f"the candidate is {bundles.candidate}, not the bench's own bundle {bundle}"
