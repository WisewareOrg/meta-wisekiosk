"""The commit hook refuses a commit whose content carries site identity, and accepts one that does not.

Each case commits in a throwaway repository that runs this directory's hooks. Every identity-shaped
value is fabricated and assembled at run time, so this file carries none.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent
ADDRESS = ".".join(["10", "9", "8", "7"])
KNOWN = "lobby" + "-kiosk-zz"
LATER = "foyer" + "-kiosk-qq"


class Checkout:
    """A throwaway repository whose `core.hooksPath` is a copy of this directory."""

    def __init__(self, root: Path, home: Path) -> None:
        """Create the repository, its hooks and its known values, and commit the hooks.

        Args:
            root: where the repository is created.
            home: an empty home directory, so no global git configuration or hook applies.
        """
        self.root = root
        self.env = {
            **os.environ,
            "HOME": str(home),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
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

    def git(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Run git in the repository; a failure fails the test.

        Args:
            *args: the git arguments.

        Returns:
            The finished process.
        """
        return subprocess.run(["git", *args], cwd=self.root, env=self.env, capture_output=True, text=True, check=True)

    def write(self, name: str, text: str) -> None:
        """Write a file in the working tree.

        Args:
            name: the path relative to the root.
            text: the content.
        """
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def stage(self, name: str, text: str) -> None:
        """Write a file and stage it.

        Args:
            name: the path relative to the root.
            text: the content.
        """
        self.write(name, text)
        self.git("add", "--", name)

    def known(self, *values: str) -> None:
        """Write the gitignored known-value list.

        Args:
            *values: the known values, one rule each.
        """
        rules = "".join(
            f"\n[[rules]]\nid = \"identity-known-{n}\"\ndescription = \"known value {n}\"\nregex = '''\\Q{v}\\E'''\n"
            for n, v in enumerate(values, 1)
        )
        self.write("local/identity.toml", '[extend]\npath = ".githooks/identity.toml"\n' + rules)

    def commit(self) -> subprocess.CompletedProcess[str]:
        """Commit what is staged, through the hook.

        Returns:
            The finished `git commit`, whose exit status is the hook's verdict.
        """
        return subprocess.run(
            ["git", "commit", "-q", "-m", "case"],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )


@pytest.fixture
def checkout(tmp_path: Path) -> Checkout:
    """A fresh throwaway repository.

    Args:
        tmp_path: the test's scratch directory.

    Returns:
        The repository.
    """
    (tmp_path / "home").mkdir()
    return Checkout(tmp_path / "repo", tmp_path / "home")


def refused(run: subprocess.CompletedProcess[str]) -> bool:
    """Whether the hook refused the commit.

    Args:
        run: the finished `git commit`.

    Returns:
        True when the commit was refused.
    """
    return run.returncode != 0


def test_a_clean_change_is_accepted(checkout: Checkout) -> None:
    """A change with no identity in it commits."""
    checkout.stage("notes.txt", "nothing to see\n")

    run = checkout.commit()

    assert not refused(run), run.stdout + run.stderr


def test_a_staged_address_is_refused_by_file_line_and_remedy(checkout: Checkout) -> None:
    """The refusal names where the value is and what to do about it."""
    checkout.stage("notes.txt", f"first line\nssh root@{ADDRESS}\n")

    run = checkout.commit()

    assert refused(run)
    assert "notes.txt:2" in run.stdout + run.stderr
    assert "find-board" in run.stdout + run.stderr


def test_a_staged_known_value_is_refused(checkout: Checkout) -> None:
    """A value on the gitignored known list cannot be committed."""
    checkout.stage("notes.txt", f"host {KNOWN}\n")

    assert refused(checkout.commit())


def test_a_value_fixed_only_in_the_working_copy_is_refused(checkout: Checkout) -> None:
    """The hook judges what the commit contains, not the working tree."""
    checkout.stage("notes.txt", f"ssh root@{ADDRESS}\n")
    checkout.write("notes.txt", "fixed\n")

    assert refused(checkout.commit())


def test_a_value_deleted_only_from_the_working_copy_is_refused(checkout: Checkout) -> None:
    """A staged file missing from the working tree is still judged."""
    checkout.stage("notes.txt", f"ssh root@{ADDRESS}\n")
    (checkout.root / "notes.txt").unlink()

    assert refused(checkout.commit())


def test_a_newly_known_value_in_a_committed_file_is_refused(checkout: Checkout) -> None:
    """A value added to the known list is checked against files already committed."""
    checkout.stage("older.txt", f"host {LATER}\n")
    checkout.git("commit", "-q", "--no-verify", "-m", "before it was known")
    checkout.known(KNOWN, LATER)
    checkout.stage("notes.txt", "unrelated\n")

    assert refused(checkout.commit())


def test_a_gitleaks_allow_comment_exempts_nothing(checkout: Checkout) -> None:
    """An inline allow comment does not exempt a line from the identity scan."""
    checkout.stage("notes.txt", f"ssh root@{ADDRESS}  # gitleaks" + ":allow\n")

    assert refused(checkout.commit())


@pytest.mark.parametrize(
    "files",
    [
        {
            "notes.txt": f"ssh root@{ADDRESS}\n",
            ".gitleaksignore": "notes.txt:identity-private-ipv4:1\n./notes.txt:identity-private-ipv4:1\n",
        },
        {".gitleaksignore": "x\n", ".gitleaksignore.scanned": f"ssh root@{ADDRESS}\n"},
        {".gitleaksignore": f"ssh root@{ADDRESS}\n"},
        {"notes.txt": f"ssh root@{ADDRESS}\n", ".gitleaksignore/fingerprints": "notes.txt:identity-private-ipv4:1\n"},
    ],
    ids=["fingerprints for the finding", "beside a file holding the value", "holding the value", "a directory"],
)
def test_a_staged_gitleaksignore_exempts_nothing(checkout: Checkout, files: dict[str, str]) -> None:
    """A committed .gitleaksignore neither suppresses a finding nor escapes the scan itself.

    Args:
        checkout: the throwaway repository.
        files: the files the commit stages.
    """
    for name, text in files.items():
        checkout.stage(name, text)

    assert refused(checkout.commit())


def test_a_clean_gitleaksignore_commits(checkout: Checkout) -> None:
    """Moving a clean .gitleaksignore aside costs a clean commit nothing."""
    checkout.stage(".gitleaksignore", "x\n")
    checkout.stage(".gitleaksignore.scanned", "clean\n")

    run = checkout.commit()

    assert not refused(run), run.stdout + run.stderr


def test_the_hook_refuses_without_the_known_values(checkout: Checkout) -> None:
    """With no known list, the scan cannot look for a hostname or an SSID, so the commit is refused."""
    (checkout.root / "local" / "identity.toml").unlink()
    checkout.stage("notes.txt", "nothing to see\n")

    run = checkout.commit()

    assert refused(run)
    assert "local/identity.toml" in run.stdout + run.stderr


def test_the_hook_refuses_an_empty_known_list(checkout: Checkout) -> None:
    """A known list with no rule scans for no known value, so the commit is refused."""
    checkout.known()
    checkout.stage("notes.txt", "nothing to see\n")

    run = checkout.commit()

    assert refused(run)
    assert "local/identity.toml" in run.stdout + run.stderr
