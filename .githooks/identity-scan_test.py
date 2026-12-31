"""The commit hook and the identity scan it runs refuse site identity.

Each case works in a throwaway repository that holds a copy of this directory. Every identity-shaped value
is fabricated and assembled at run time, so this file carries none.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent
ADDRESS = ".".join(["10", "9", "8", "7"])
ALLOW_COMMENT = "# gitleaks" + ":allow"
KNOWN = "lobby" + "-kiosk-zz"
PATTERN = "identity-private-ipv4"
LINE = f"ssh root@{ADDRESS}\n"
# A report line: two spaces, the path, a colon, the line number, two spaces, the description.
REPORTED = re.compile(r"^  (?P<path>\S+):(?P<line>\d+)  ", re.MULTILINE)


class Checkout:
    """A throwaway repository whose `core.hooksPath` is a copy of this directory, with a known-value list."""

    def __init__(self, root: Path, home: Path) -> None:
        """Create the repository, its hooks and its known values, and commit the hooks.

        Args:
            root: where the repository is created.
            home: an empty home directory, so no global git configuration or hook applies.
        """
        self.root = root
        # Git's own variables are dropped: a GIT_DIR or GIT_INDEX_FILE inherited from a hook or a
        # worktree would point every call at the developer's repository.
        self.env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        self.env |= {"HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "test")
        self.git("config", "core.hooksPath", ".githooks")
        shutil.copytree(HOOKS, root / ".githooks", ignore=shutil.ignore_patterns("*_test.py", "__pycache__"))
        self.write(".gitignore", "local/\n")
        self.known(KNOWN)
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "base")

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        """Run git in the repository.

        Args:
            *args: the git arguments.
            check: whether a non-zero exit fails the test.

        Returns:
            The finished process.
        """
        return subprocess.run(["git", *args], cwd=self.root, env=self.env, capture_output=True, text=True, check=check)

    def write(self, name: str, text: str) -> None:
        """Write a file in the working tree.

        Args:
            name: the path relative to the root.
            text: the content.
        """
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def stage(self, files: dict[str, str]) -> None:
        """Write files and stage them.

        Args:
            files: the content of each path, relative to the root.
        """
        for name, text in files.items():
            self.write(name, text)
            self.git("add", "--", name)

    def known(self, *values: str) -> None:
        """Write the gitignored known-value list, one rule per value.

        Args:
            *values: the known values.
        """
        self.write(
            "local/identity.toml",
            "".join(
                f"[[rules]]\nid = \"known-{n}\"\ndescription = \"known value {n}\"\nregex = '''\\Q{v}\\E'''\n\n"
                for n, v in enumerate(values, 1)
            ),
        )

    def scan(self, known: Path | None = None) -> subprocess.CompletedProcess[str]:
        """Run the identity scan over the index, as CI does.

        Args:
            known: a known-value file, or None for the patterns alone.

        Returns:
            The finished scan.
        """
        args = [str(self.root / ".githooks" / "identity-scan.sh")] + ([str(known)] if known else [])
        return subprocess.run(args, cwd=self.root, env=self.env, capture_output=True, text=True, check=False)

    def commit(self) -> subprocess.CompletedProcess[str]:
        """Commit what is staged, through the hook.

        Returns:
            The finished `git commit`, whose exit status is the hook's verdict.
        """
        return self.git("commit", "-q", "-m", "case", check=False)


def reported(run: subprocess.CompletedProcess[str]) -> set[str]:
    """The `path:line` locations a refusal reports.

    Args:
        run: the finished scan or commit.

    Returns:
        Each reported location; empty when the run succeeded, since a passing run refused nothing.
    """
    if run.returncode == 0:
        return set()
    # git commit passes a hook's standard output to its standard error.
    return {f"{hit['path']}:{hit['line']}" for hit in REPORTED.finditer(run.stdout + run.stderr)}


def output(run: subprocess.CompletedProcess[str]) -> str:
    """Everything a run printed, for an assertion message.

    Args:
        run: the finished scan or commit.

    Returns:
        Its exit status, standard output and standard error.
    """
    return f"exit {run.returncode}\n{run.stdout}{run.stderr}"


class InCheckout:
    """Each test starts in a fresh throwaway repository."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Create a fresh throwaway repository.

        Args:
            tmp_path: the test's scratch directory.
        """
        (tmp_path / "home").mkdir()
        self.checkout = Checkout(tmp_path / "repo", tmp_path / "home")


class TestCommitHook(InCheckout):
    """`.githooks/pre-commit` runs the identity scan over what the commit contains, with the known values."""

    def test_a_clean_change_commits(self) -> None:
        """A change with no identity in it commits."""
        self.checkout.stage({"notes.txt": "nothing to see\n"})

        run = self.checkout.commit()

        assert run.returncode == 0, output(run)

    @pytest.mark.parametrize(
        "files",
        [
            {"notes.txt": LINE},
            {"notes.txt": f"host {KNOWN}\n"},
            {"notes.txt": LINE, ".gitleaksignore": f"notes.txt:{PATTERN}:1\n"},
            {"sub/notes.txt": LINE, "sub/.gitleaksignore": f"sub/notes.txt:{PATTERN}:1\n"},
            {"notes.txt": f"{LINE.rstrip()} {ALLOW_COMMENT}\n"},
            {"notes.txt": "nothing to see\n", ".gitleaksignore": "", ".gitleaksignore.bak": LINE},
        ],
        ids=[
            "a pattern",
            "a known value",
            "a root .gitleaksignore",
            "a nested .gitleaksignore",
            "an allow-comment line",
            "a file named beside the root .gitleaksignore",
        ],
    )
    def test_a_staged_identity_is_refused(self, files: dict[str, str]) -> None:
        """The hook scans with the patterns and the known values together, and no committed file exempts one.

        Args:
            files: the staged content.
        """
        self.checkout.stage(files)

        run = self.checkout.commit()

        held = {f"{name}:1" for name, text in files.items() if ADDRESS in text or KNOWN in text}
        assert reported(run) & held, output(run)

    def test_an_ignore_file_beside_clean_content_commits(self) -> None:
        """A committed `.gitleaksignore` that exempts nothing in a clean change does not refuse it."""
        self.checkout.stage({"notes.txt": "nothing to see\n", ".gitleaksignore": f"notes.txt:{PATTERN}:1\n"})

        run = self.checkout.commit()

        assert run.returncode == 0, output(run)

    def test_a_value_fixed_only_in_the_working_copy_is_refused(self) -> None:
        """The hook judges what the commit contains, not the working tree."""
        self.checkout.stage({"notes.txt": LINE})
        self.checkout.write("notes.txt", "fixed\n")

        run = self.checkout.commit()

        assert "notes.txt:1" in reported(run), output(run)

    def test_a_value_deleted_only_from_the_working_copy_is_refused(self) -> None:
        """A staged file missing from the working tree is still judged."""
        self.checkout.stage({"notes.txt": LINE})
        (self.checkout.root / "notes.txt").unlink()

        run = self.checkout.commit()

        assert "notes.txt:1" in reported(run), output(run)

    @pytest.mark.parametrize("values", [None, ()], ids=["missing", "holding no rule"])
    def test_an_incomplete_known_list_refuses_the_commit(self, values: tuple[str, ...] | None) -> None:
        """Without a known value the scan cannot look for a hostname or an SSID, so the commit is refused.

        Args:
            values: the known values the list holds, or None for no list.
        """
        if values is None:
            (self.checkout.root / "local" / "identity.toml").unlink()
        else:
            self.checkout.known(*values)
        self.checkout.stage({"notes.txt": "nothing to see\n"})

        run = self.checkout.commit()

        assert run.returncode != 0, output(run)
        assert "local/identity.toml" in run.stderr, output(run)


class TestScan(InCheckout):
    """`.githooks/identity-scan.sh` run by itself, as CI and a developer run it."""

    def test_the_patterns_alone_refuse_an_address(self) -> None:
        """With no known values, as in CI where `local/` does not exist, a pattern finding refuses."""
        self.checkout.stage({"notes.txt": LINE})

        run = self.checkout.scan()

        assert "notes.txt:1" in reported(run), output(run)

    @pytest.mark.parametrize(
        "id_line",
        [f'id = "{PATTERN}"', f"id = '{PATTERN}'", f'id="{PATTERN}"', f'id = "{PATTERN}"  # copied'],
        ids=["double-quoted", "single-quoted", "no spaces", "trailing comment"],
    )
    def test_a_known_rule_cannot_replace_a_pattern(self, id_line: str) -> None:
        """A known-value rule that borrows a pattern's id is refused, however the id line is spelled.

        Args:
            id_line: the known rule's `id` line.
        """
        known = self.checkout.root / "local" / "identity.toml"
        self.checkout.write(
            "local/identity.toml",
            f"[[rules]]\n{id_line}\ndescription = \"clash\"\nregex = '''(\\Qzz-nothing\\E)'''\n",
        )
        self.checkout.stage({"notes.txt": LINE})

        run = self.checkout.scan(known)

        assert run.returncode != 0, output(run)
        assert "replaces the pattern" in run.stderr, output(run)

    def test_a_pattern_file_with_no_readable_id_refuses_the_scan(self) -> None:
        """The id check cannot run when the patterns' ids are spelled out of its reach, so the scan refuses."""
        patterns = self.checkout.root / ".githooks" / "identity.toml"
        respelled = re.sub(r'^id = "(.*)"$', r"id = '\1'", patterns.read_text(encoding="utf-8"), flags=re.MULTILINE)
        self.checkout.stage({".githooks/identity.toml": respelled})

        run = self.checkout.scan(self.checkout.root / "local" / "identity.toml")

        assert run.returncode != 0, output(run)
        assert "no pattern ids found" in run.stderr, output(run)
