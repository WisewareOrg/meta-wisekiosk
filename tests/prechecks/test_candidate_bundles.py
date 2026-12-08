"""The image-update tests' bundles are derived from the candidate the board was installed with."""

import contextlib
import subprocess
import tempfile
from pathlib import Path

import pytest
from repo_tree import ROOT


def test_the_bundle_script_is_handed_the_fetched_candidate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The script's last argument is the fetched bundle `just kiosk-ota` leaves, as the container sees it.

    Args:
        monkeypatch: puts the suite's modules on the import path and stands in for the build container.
        tmp_path: where the run directory is made.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    monkeypatch.syspath_prepend(str(ROOT / "tests" / "target_suite"))
    import candidate_bundles
    import just_values

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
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
        (run_dir / "candidate.path").write_text("candidate\n")
        return None

    monkeypatch.setattr(subprocess, "run", stand_in)
    fetched = Path(just_values.evaluate("fetched-bundle-file")).relative_to(ROOT)

    with contextlib.ExitStack() as cleanup:
        candidate_bundles.CandidateBundles.build(cleanup, "a-commit")

    assert scripts[0].split()[-1] == f"/work/{fetched}"
