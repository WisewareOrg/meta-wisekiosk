"""The install, flash, commit, diagnose and in-suite build routes each run the check or hold that guards them."""

import contextlib
import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import cast

import pytest
from repo_tree import ROOT, Repo

SUITE_DIR = ROOT / "tests" / "target_suite"
BENCH_BUILD = [str(Path(sys.executable).with_name("bench")), "exec", "build", "--"]

GATE_TREE = r'^[^#]*reproducibility-gate\.sh" --tree'
GATE_IMAGE = r'^[^#]*reproducibility-gate\.sh" --image'
SCAN = r'^[^#]*gitleaks dir \. --config "\$known"'
SCAN_CI = r"^[^#]*gitleaks dir \. --config \.githooks/identity\.toml"
NO_INLINE_EXEMPTION = r"^[^#]*gitleaks dir .*--ignore-gitleaks-allow"
DIAGNOSE_SKIPS_BUILD = r"^[^#]*bench test .*--skip-build .*-- tests/diagnostics"
DIAGNOSE_DESELECTS_TARGET = r"^[^#]*bench test .* -- tests/diagnostics .*--deselect tests/target_suite([[:space:]]|$)"


class TestGateWiring:
    """A deleted call line cannot be prevented, only seen; each row reads one call."""

    @pytest.fixture(autouse=True)
    def setup(self) -> None:
        """Open the repository the prechecks run in."""
        self.repo = Repo(ROOT)

    def test_kiosk_install_runs_the_gate_on_the_tree(self) -> None:
        """An install that skips the tree check ships a build nobody can name."""
        hits = self.repo.grep(GATE_TREE, "tools/kiosk-install.sh")

        assert hits, "tools/kiosk-install.sh no longer runs reproducibility-gate.sh --tree on a non-comment line"

    def test_flash_runs_the_gate_on_the_image(self) -> None:
        """A flash that skips the image check can write a stale or foreign image to a card."""
        hits = self.repo.grep(GATE_IMAGE, "tools/flash.sh")

        assert hits, "tools/flash.sh no longer runs reproducibility-gate.sh --image on a non-comment line"

    def test_the_commit_hook_runs_the_identity_scan(self) -> None:
        """A hook without the scan lets device identity be committed."""
        hits = self.repo.grep(SCAN, ".githooks/pre-commit")

        assert hits, ".githooks/pre-commit no longer runs gitleaks dir with the known values on a non-comment line"

    @pytest.mark.parametrize("path", [".githooks/pre-commit", ".github/workflows/guards.yml"])
    def test_the_identity_scan_honours_no_inline_exemption(self, path: str) -> None:
        """A `gitleaks:allow` comment would exempt a line the identity scan must see.

        Args:
            path: the file that runs the scan.
        """
        hits = self.repo.grep(NO_INLINE_EXEMPTION, path)

        assert hits, f"{path} runs the identity scan without --ignore-gitleaks-allow"

    def test_ci_runs_the_identity_patterns(self) -> None:
        """CI has no gitignored known values, so it runs the committed patterns alone."""
        hits = self.repo.grep(SCAN_CI, ".github/workflows/guards.yml")

        assert hits, "guards.yml no longer runs gitleaks dir with .githooks/identity.toml on a non-comment line"

    def test_kiosk_diagnose_never_builds(self) -> None:
        """`--skip-build` is a runner flag, so it sits before `--`; a diagnose run that builds installs to the board."""
        hits = self.repo.grep(DIAGNOSE_SKIPS_BUILD, "Justfile")

        assert hits, "the Justfile has no non-comment `bench test ... --skip-build ... -- tests/diagnostics` line"

    def test_kiosk_diagnose_leaves_out_the_target_suite(self) -> None:
        """Without the deselect, the bank runs the target suite's crash and power-cut cases on the board."""
        hits = self.repo.grep(DIAGNOSE_DESELECTS_TARGET, "Justfile")

        assert hits, (
            "the Justfile has no non-comment `bench test ... -- tests/diagnostics ... --deselect tests/target_suite` "
            "line (spelled relative to the root, with a space, not `--deselect=`)"
        )


class _BuildStarted(Exception):
    """Raised by the recording stand-in for `subprocess.run`, so no build runs."""


class TestInSuiteBuildsRunThroughTheBench:
    """An in-job build that skips `bench exec build --` runs unserialised, and nothing else notices."""

    @pytest.fixture(autouse=True)
    def record_argv(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Replace `subprocess.run` with a stand-in that records its argv and stops the call.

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
                _BuildStarted: always, so no build runs.
            """
            self.argv = [str(word) for word in argv]
            raise _BuildStarted

        monkeypatch.syspath_prepend(str(SUITE_DIR))
        monkeypatch.syspath_prepend(str(ROOT / "tests"))
        import just_values

        def evaluate(name: str) -> str:
            """Answer only the kas file's variable.

            Args:
                name: the Justfile variable asked for.

            Returns:
                The stand-in kas file name.
            """
            answers = {"config": "kiosk-wiring.yaml"}
            assert name in answers, f"the build asked for {name!r}, which no wiring test provides"
            return answers[name]

        monkeypatch.setattr(just_values, "evaluate", evaluate)
        monkeypatch.setattr(subprocess, "run", run)

    def test_the_pinned_bench_exists_in_the_suite_environment(self) -> None:
        """The in-suite builds name a `bench` that is installed, or they fail with `FileNotFoundError` on hardware."""
        assert Path(BENCH_BUILD[0]).is_file(), (
            f"{BENCH_BUILD[0]} is not installed in the suite environment; wisebench must stay in the dev dependencies"
        )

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

    def test_container_dir_runs_kas_run_behind_the_pinned_bench(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """The suite environment's own `bench`, never the host's on `PATH`, takes the build hold.

        Args:
            monkeypatch: points `ContainerDir.REPO` at the scratch directory.
            tmp_path: the scratch repository root.
        """
        container_dir = self.load("container_dir")
        monkeypatch.setattr(container_dir.ContainerDir, "REPO", tmp_path)
        with contextlib.ExitStack() as cleanup:
            directory = container_dir.ContainerDir(cleanup, "wiring")

            with pytest.raises(_BuildStarted):
                directory.run_script("any.sh")

        assert self.argv[:6] == [*BENCH_BUILD, str(tmp_path / "tools" / "kas-run.sh"), "shell"]
        assert self.argv[6] == "kiosk-wiring.yaml"

    def test_candidate_bundles_runs_kas_run_behind_the_pinned_bench(self, tmp_path: Path) -> None:
        """The suite environment's own `bench`, never the host's on `PATH`, takes the build hold.

        Args:
            tmp_path: holds the stand-in bench image.
        """
        image = tmp_path / "any.raucb"
        image.write_bytes(b"")
        candidate_bundles = self.load("candidate_bundles")
        with contextlib.ExitStack() as cleanup, pytest.raises(_BuildStarted):
            candidate_bundles.CandidateBundles.build(cleanup, "any-commit", image)

        expected = SUITE_DIR.parent.parent / "tools" / "kas-run.sh"
        assert self.argv[:6] == [*BENCH_BUILD, str(expected), "shell"]
        assert self.argv[6] == "kiosk-wiring.yaml"


def test_the_install_command_is_the_kiosk_install_recipe_given_the_board_then_the_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`Updates.bench_image_install_command` gives `just kiosk-install` the place as `board` and the image as `bundle`.

    Args:
        monkeypatch: puts the suite's modules on the import path.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    from board import Board
    from board.updates import Updates
    from just_values import recipe_parameters

    board_stand_in = SimpleNamespace(place="a-place")
    command = Updates(cast("Board", board_stand_in)).bench_image_install_command(Path("/bench/image.raucb"))

    assert command[:2] == ["just", "kiosk-install"], f"the command runs {command[:2]}, not the kiosk-install recipe"
    given = dict(zip(recipe_parameters("kiosk-install"), command[2:], strict=True))
    assert given == {"board": "a-place", "bundle": "/bench/image.raucb"}, (
        f"the recipe's parameters get {given}; board is the place and bundle is the image"
    )
