"""The order in which the board's own cleanup deletes its archived journal files, read from a hard-linked snapshot."""

import re
from pathlib import Path
from typing import NamedTuple

SCRIPT_PATH = "/tmp/test-cleanup-order.sh"
SNAPSHOT_DIR = "/data/test-journal-snapshot"
_STEP = re.compile(r"^step (\d+) files=(\d+) marker=([01]) older=(\d+)$")
SCRIPT_SRC = str(Path(__file__).resolve().parents[2] / "target_suite" / "cleanup-order.sh")


class CleanupStep(NamedTuple):
    """The snapshot after journald's cleanup deleted `deleted` files.

    Attributes:
        deleted: how many files the cleanup has deleted.
        files: how many files remain.
        marker_readable: whether the marker is readable.
        older_boots: how many boots other than the cut-off boot remain readable.
    """

    deleted: int
    files: int
    marker_readable: bool
    older_boots: int


class CleanupOrder(NamedTuple):
    """The order in which cleanup deleted a snapshot's files, step by step.

    Attributes:
        steps: the snapshot before any deletion, then after each; at least one.
    """

    steps: list[CleanupStep]

    @classmethod
    def parse(cls, lines: list[str]) -> "CleanupOrder":
        """Read the cleanup script's output.

        Args:
            lines: its stdout lines.

        Returns:
            The order, from every `step` line.

        Raises:
            ValueError: the output has no step line, or a step line it cannot read.
        """
        steps = []
        for line in lines:
            if not line.startswith("step "):
                continue
            found = _STEP.match(line.strip())
            if not found:
                raise ValueError(f"unreadable step line {line!r}")
            steps.append(CleanupStep(int(found[1]), int(found[2]), found[3] == "1", int(found[4])))
        if not steps:
            raise ValueError(f"no step line in {lines!r}")
        return cls(steps)

    @property
    def snapshot_files(self) -> int:
        """How many archived files the snapshot held before any deletion."""
        return self.steps[0].files

    @property
    def marker_deleted_at(self) -> int | None:
        """The first step at which the marker was no longer readable; None if it never went."""
        return next((step.deleted for step in self.steps if not step.marker_readable), None)

    @property
    def older_logs_gone_at(self) -> int | None:
        """The first step at which no boot but the cut-off boot was readable; None if one always was."""
        return next((step.deleted for step in self.steps if step.older_boots == 0), None)

    def marker_outlasts_older_logs(self) -> bool:
        """Whether the marker was deleted no sooner than any log older than it.

        Returns:
            False if the marker was deleted while a log of an earlier boot remained.
        """
        gone = self.marker_deleted_at
        if gone is None:
            return True
        older = self.older_logs_gone_at
        return older is not None and older <= gone
