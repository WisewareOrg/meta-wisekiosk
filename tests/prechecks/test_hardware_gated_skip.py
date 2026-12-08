"""A bench without a switched plug skips the power-cut cases and runs every other; a bench with one skips none."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from repo_tree import ROOT

POWER_CUT_CASES = {"TST002", "TST003", "TST012", "TST021"}

ENV_WITHOUT_PLUG = """\
targets:
  main:
    resources:
      RemotePlace:
        name: placeholder
    drivers:
      SSHDriver: {}
"""

ENV_WITH_PLUG_DICT_DRIVERS = (
    ENV_WITHOUT_PLUG
    + """\
      ExternalPowerDriver:
        cmd_on: "true"
        cmd_off: "true"
"""
)

ENV_WITH_PLUG_LIST_DRIVERS = """\
targets:
  main:
    resources:
      RemotePlace:
        name: placeholder
    drivers:
      - SSHDriver: {}
      - ExternalPowerDriver:
          cmd_on: "true"
          cmd_off: "true"
"""


class TestHardwareGatedSkip:
    """The target suite's collection, planned against a minimal env file, skips what the bench cannot drive."""

    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path: Path) -> None:
        """Remember the scratch directory the env file and the report log go in.

        Args:
            tmp_path: the scratch directory.
        """
        self.tmp_path = tmp_path

    def setup_outcomes(self, env_text: str) -> list[tuple[str, str, str]]:
        """Plan the real target suite against an env file; read each case's setup outcome from the report log.

        `--setup-plan` runs no fixture and no test body, so no board is touched.

        Args:
            env_text: the labgrid env file's text.

        Returns:
            Each case's id, setup outcome and reason (empty unless skipped); a case id may repeat across tests.
        """
        env_file = self.tmp_path / "env.yaml"
        env_file.write_text(env_text)
        report = self.tmp_path / "report.jsonl"
        environ = {key: value for key, value in os.environ.items() if key != "LG_ENV"}
        run = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "tests/target_suite",
                "--lg-env",
                str(env_file),
                "--setup-plan",
                "-p",
                "no:cacheprovider",
                "--report-log",
                str(report),
            ],
            cwd=ROOT,
            env=environ,
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.returncode == 0, run.stdout + run.stderr
        outcomes = []
        for line in report.read_text().splitlines():
            entry = json.loads(line)
            if entry.get("$report_type") == "TestReport" and entry["when"] == "setup":
                case_id = entry["nodeid"].rsplit("[", 1)[-1].rstrip("]")
                reason = str(entry["longrepr"]) if entry["outcome"] == "skipped" else ""
                outcomes.append((case_id, entry["outcome"], reason))
        return outcomes

    def test_a_bench_without_the_plug_skips_exactly_the_power_cut_cases(self) -> None:
        """Without an ExternalPowerDriver, TST002, TST003, TST012 and TST021 are skipped, naming the driver."""
        outcomes = self.setup_outcomes(ENV_WITHOUT_PLUG)

        skipped = [(case_id, reason) for case_id, outcome, reason in outcomes if outcome == "skipped"]
        assert {case_id for case_id, _ in skipped} == POWER_CUT_CASES
        assert all("ExternalPowerDriver" in reason for _, reason in skipped)

    @pytest.mark.parametrize(
        "env_text", [ENV_WITH_PLUG_DICT_DRIVERS, ENV_WITH_PLUG_LIST_DRIVERS], ids=["dict-drivers", "list-drivers"]
    )
    def test_a_bench_with_the_plug_skips_nothing(self, env_text: str) -> None:
        """With an ExternalPowerDriver, in either spelling of `drivers:`, no case is skipped.

        Args:
            env_text: the env file, with the plug.
        """
        outcomes = self.setup_outcomes(env_text)

        assert outcomes
        assert [case_id for case_id, outcome, _ in outcomes if outcome == "skipped"] == []
