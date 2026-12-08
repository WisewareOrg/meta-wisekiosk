"""The image-update tests' bundles are derived from the kept bundle the board was installed with."""

import contextlib
import subprocess
import tempfile
from pathlib import Path
from typing import Any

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
    bundle = kept / Path(just_values.evaluate("kiosk-bundle-file")).name
    bundle.parent.mkdir(parents=True)
    bundle.write_bytes(b"kept bundle")
    monkeypatch.setenv("BENCH_IMAGE_DIR", str(kept))
    real_run = subprocess.run
    seen: dict[str, Any] = {}

    def stand_in(command: list[str], **kwargs: object) -> object:
        """Run `just` for real; take any other command as the build container's script and record what it sees.

        Args:
            command: the command.
            **kwargs: its keyword arguments.

        Returns:
            What `just` returns; None for the script.
        """
        if command[0] == "just":
            return real_run(command, **kwargs)
        words = command[-1].split()
        run_dir = Path(words[2])
        handed = Path(words[-1])
        seen["run_dir"] = run_dir
        seen["handed"] = handed
        seen["handed_bytes"] = handed.read_bytes()
        (run_dir / "candidate.hash").write_text("hash\n")
        return None

    monkeypatch.setattr(subprocess, "run", stand_in)

    with contextlib.ExitStack() as cleanup:
        bundles = candidate_bundles.CandidateBundles.build(cleanup, "a-commit")

    assert seen["handed"].parent == seen["run_dir"]
    assert seen["handed_bytes"] == b"kept bundle"
    assert bundles.candidate == bundle
