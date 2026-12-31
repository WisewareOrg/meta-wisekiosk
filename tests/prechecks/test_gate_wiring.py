"""The flash, commit, diagnose and in-suite build routes each run the check that guards them."""

import contextlib
import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import cast

import pytest
from repo_tree import ROOT, Repo

SUITE_DIR = ROOT / "tests" / "target_suite"

GATE_IMAGE = r"^[^#]*reproducibility-gate\.py[^#]*--image"
SCAN_CI = r"^[^#]*\.githooks/identity-scan\.sh"
DIAGNOSE_RUNS_BANK = r"^[^#]*pytest tests/diagnostics([[:space:]]|$)"


class TestGateWiring:
    """A deleted call line cannot be prevented, only seen; each row reads one call."""

    @pytest.fixture(autouse=True)
    def setup(self) -> None:
        """Open the repository the prechecks run in."""
        self.repo = Repo(ROOT)

    def test_flash_runs_the_gate_on_the_image(self) -> None:
        """A flash that skips the image check can write a stale or foreign image to a card."""
        hits = self.repo.grep(GATE_IMAGE, "tools/flash.py")

        assert hits, "tools/flash.py no longer runs reproducibility-gate.py --image on a non-comment line"

    def test_ci_runs_the_identity_scan(self) -> None:
        """CI's identity scan is the only one a `--no-verify` commit meets."""
        hits = self.repo.grep(SCAN_CI, ".github/workflows/guards.yml")

        assert hits, "guards.yml runs `.githooks/identity-scan.sh` on no non-comment line"

    def test_kiosk_diagnose_runs_the_bank_alone(self) -> None:
        """A diagnose run that also named the target suite would run its crash and power-cut cases on the board."""
        hits = self.repo.grep(DIAGNOSE_RUNS_BANK, "Justfile")

        assert hits, "the Justfile has no non-comment `pytest tests/diagnostics` line"
        assert not [hit for hit in hits if "tests/target_suite" in hit or "--bench-candidate" in hit], (
            f"a diagnose line names the target suite or a candidate to build: {hits}"
        )


class _BuildStartedError(Exception):
    """Raised by the recording mock of `subprocess.run`, so no build runs."""


class TestInSuiteBuildsRunKasRun:
    """An in-suite build that skips `tools/kas-run.sh` runs a `kas` that has none of the build inputs written."""

    @pytest.fixture(autouse=True)
    def record_argv(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Replace `subprocess.run` with a mock that records its argv and stops the call.

        Args:
            monkeypatch: replaces `subprocess.run` and `just_values.evaluate`, and puts the suite directories on
                `sys.path`.
        """
        self.argv: list[str] = []

        def run(argv: list[str], **_kwargs: object) -> None:
            """Record the argv and stop the call.

            Args:
                argv: the command the code under test would run.
                **_kwargs: the call's other keyword arguments, ignored.

            Raises:
                _BuildStartedError: always, so no build runs.
            """
            self.argv = [str(word) for word in argv]
            raise _BuildStartedError

        monkeypatch.syspath_prepend(str(SUITE_DIR))
        monkeypatch.syspath_prepend(str(ROOT / "tests"))
        import just_values

        def evaluate(name: str) -> str:
            """Answer only the kas file's variable.

            Args:
                name: the Justfile variable asked for.

            Returns:
                The mock kas file name.
            """
            answers = {"config": "kiosk-wiring.yaml"}
            assert name in answers, f"the build asked for {name!r}, which no wiring test provides"
            return answers[name]

        monkeypatch.setattr(just_values, "evaluate", evaluate)
        monkeypatch.setattr(subprocess, "run", run)

    @staticmethod
    def load(name: str) -> ModuleType:
        """Load a module of the target suite by path.

        Args:
            name: the module's file name without `.py`.

        Returns:
            The module.
        """
        spec = importlib.util.spec_from_file_location(f"wiring_{name}", SUITE_DIR / f"{name}.py")
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_container_dir_runs_kas_run(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """A script run in the build container goes through the checkout's `tools/kas-run.sh shell`.

        Args:
            monkeypatch: points `ContainerDir.REPO` at the scratch directory.
            tmp_path: the scratch repository root.
        """
        container_dir = self.load("container_dir")
        monkeypatch.setattr(container_dir.ContainerDir, "REPO", tmp_path)
        with contextlib.ExitStack() as cleanup:
            directory = container_dir.ContainerDir(cleanup, "wiring")

            with pytest.raises(_BuildStartedError):
                directory.run_script("any.sh")

        assert self.argv[:3] == [str(tmp_path / "tools" / "kas-run.sh"), "shell", "kiosk-wiring.yaml"]

    def test_candidate_bundles_runs_kas_run(self, tmp_path: Path) -> None:
        """The candidate bundles are built through the repository's `tools/kas-run.sh shell`.

        Args:
            tmp_path: holds the mock candidate image.
        """
        image = tmp_path / "any.raucb"
        image.write_bytes(b"")
        candidate_bundles = self.load("candidate_bundles")
        with contextlib.ExitStack() as cleanup, pytest.raises(_BuildStartedError):
            candidate_bundles.CandidateBundles.build(cleanup, "any-commit", image)

        expected = SUITE_DIR.parent.parent / "tools" / "kas-run.sh"
        assert self.argv[:3] == [str(expected), "shell", "kiosk-wiring.yaml"]


def test_the_install_command_is_the_kiosk_install_recipe_given_the_board_then_the_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`Updates.bench_image_install_command` gives `just kiosk-install` the board's address as `board` and the image as `bundle`.

    Args:
        monkeypatch: puts the suite's modules on the import path.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    from board import Board
    from board.updates import Updates
    from just_values import recipe_parameters

    mock_board = SimpleNamespace(address="a-board")
    command = Updates(cast("Board", mock_board)).bench_image_install_command(Path("/bench/image.raucb"))

    assert command[:2] == ["just", "kiosk-install"], f"the command runs {command[:2]}, not the kiosk-install recipe"
    given = dict(zip(recipe_parameters("kiosk-install"), command[2:], strict=True))
    assert given == {"board": "a-board", "bundle": "/bench/image.raucb"}, (
        f"the recipe's parameters get {given}; the recipe's `board` parameter gets the board's address and `bundle` gets the image"
    )
