"""The tracked tree, as the prechecks that ask git about it see it."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

KAS_ENTRY_POINTS = ("kiosk-*.yaml", "includes/kiosk.yaml")


class Repo:
    """The tracked tree, read through git so ignored and untracked files are out of scope."""

    def __init__(self, root: Path) -> None:
        """Remember the repository root.

        Args:
            root: the working tree to ask.
        """
        self.root = root

    def git(self, *args: str, ok: tuple[int, ...]) -> list[str]:
        """Run git and return its output lines; any other exit status fails the test.

        Args:
            *args: the git arguments.
            ok: the exit statuses that mean an answer. A broken git exits 128 and must not read as "no hits".

        Returns:
            The output lines.
        """
        run = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=False)
        assert run.returncode in ok, f"git {' '.join(args)} exited {run.returncode}: {run.stderr}"
        return run.stdout.splitlines()

    def grep(self, pattern: str, *pathspec: str) -> list[str]:
        """List the `path:line:text` hits of an extended-regex `git grep` over the tracked tree.

        Args:
            pattern: the extended regular expression.
            *pathspec: the pathspecs to search.

        Returns:
            The hits; empty when none.
        """
        return self.git("grep", "-nE", "-e", pattern, "--", *pathspec, ok=(0, 1))

    def tracked(self, *pathspec: str) -> list[str]:
        """List the tracked files a pathspec matches.

        Args:
            *pathspec: the pathspecs to match.

        Returns:
            The paths; empty when none match.
        """
        return self.git("ls-files", "--", *pathspec, ok=(0,))

    def assert_pathspec_matches(self, *pathspec: str) -> None:
        """Fail unless the pathspec names a tracked file, so an absence check is not vacuous.

        Args:
            *pathspec: the pathspecs an absence check searches.
        """
        assert self.tracked(*pathspec), f"no tracked file matches {pathspec}; a rename would read as clean"
