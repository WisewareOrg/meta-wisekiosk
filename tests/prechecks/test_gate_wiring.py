"""The flash, commit and diagnose routes each run the check that guards them; the board types agree."""

import re
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from repo_tree import ROOT, Repo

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


def test_the_install_command_is_the_kiosk_install_recipe_given_the_board_then_the_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`Updates.bench_image_install_command` gives `just kiosk-install` the board's address and the image.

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
        f"the recipe's parameters get {given}; `board` gets the board's address and `bundle` gets the image"
    )


class TestBoardTypes:
    """The board types are listed in two files that nothing else ties together."""

    def test_the_pipeline_and_the_merge_queue_check_name_the_same_board_types(self) -> None:
        """Both post `bench-pipeline (<machine>)`; a board type in one list only leaves the other's check unposted."""
        jenkinsfile = (ROOT / "Jenkinsfile").read_text()
        workflow = (ROOT / ".github" / "workflows" / "bench-pipeline.yml").read_text()
        listed = re.search(r"def boardTypes = \[([^\]]*)\]", jenkinsfile)
        looped = re.search(r"for machine in ([^;]+); do", workflow)
        assert listed, "the Jenkinsfile has no `def boardTypes = [...]` line to read"
        assert looped, "bench-pipeline.yml has no `for machine in ...; do` loop to read"

        in_jenkinsfile = set(re.findall(r"'([^']+)'", listed.group(1)))
        in_workflow = set(looped.group(1).split())

        assert in_jenkinsfile, "the Jenkinsfile's boardTypes list names no board type"
        assert in_workflow, "bench-pipeline.yml's machine loop names no board type"
        assert in_jenkinsfile == in_workflow, (
            f"the Jenkinsfile posts checks for {sorted(in_jenkinsfile)}, bench-pipeline.yml for {sorted(in_workflow)}"
        )
