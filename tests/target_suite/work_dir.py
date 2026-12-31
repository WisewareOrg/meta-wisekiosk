"""A work directory under the repository's `build/`, which a script run through `tools/kas-run.sh shell` writes into."""

import contextlib
import shutil
import subprocess
import uuid
from pathlib import Path

import just_values


class WorkDir:
    """A fresh directory under `build/<name>/`, removed when the cleanup unwinds, that a script writes into.

    Attributes:
        REPO: the repository root, from which `tools/kas-run.sh` runs.
        path: the directory.
    """

    REPO = Path(__file__).resolve().parents[2]
    path: Path

    def __init__(self, cleanup: contextlib.ExitStack, name: str) -> None:
        """Make the directory and register its removal.

        Args:
            cleanup: removes the directory when it unwinds.
            name: the directory under `build/` it is made in.
        """
        run = uuid.uuid4().hex
        self.path = self.REPO / "build" / name / run
        self.path.mkdir(parents=True)
        cleanup.callback(shutil.rmtree, self.path)

    def run_script(self, script: str, *args: str) -> None:
        """Run `tests/target_suite/<script>` through `tools/kas-run.sh shell` with `path` as its first argument.

        Args:
            script: the script's file name.
            *args: its further arguments.
        """
        words = " ".join((str(self.path), *args))
        subprocess.run(
            [
                str(self.REPO / "tools" / "kas-run.sh"),
                "shell",
                just_values.evaluate("config"),
                "-c",
                f"bash {self.REPO}/tests/target_suite/{script} {words}",
            ],
            cwd=self.REPO,
            check=True,
        )
