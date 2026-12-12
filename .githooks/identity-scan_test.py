"""The identity scan refuses an index that carries site identity, as CI runs it and as the commit hook runs it.

Each case works in a throwaway repository that holds a copy of this directory. Every identity-shaped value
is fabricated and assembled at run time, so this file carries none.
"""

import base64
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent
ADDRESS = ".".join(["10", "9", "8", "7"])
KNOWN = "lobby" + "-kiosk-zz"
LATER = "foyer" + "-kiosk-qq"
LINE = f"ssh root@{ADDRESS}\n"
FINGERPRINTS = "notes.txt:identity-private-ipv4:1\n./notes.txt:identity-private-ipv4:1\n"
# A report line: two spaces, the path, a colon, the line number, two spaces, the description.
REPORTED = re.compile(r"^  (?P<path>\S+):(?P<line>\d+)  ", re.MULTILINE)

CLEAN = {
    "a clean file": {"notes.txt": "nothing to see\n"},
    "a clean .gitleaksignore beside a file of the name a fixed rename used": {
        ".gitleaksignore": "x\n",
        ".gitleaksignore.scanned": "clean\n",
    },
}
# Each index the scan must refuse, and the `path:line` its refusal must name.
REFUSED = {
    "an address": ({"notes.txt": LINE}, "notes.txt:1"),
    "a gitleaks:allow line": ({"notes.txt": LINE.replace("\n", "  # gitleaks" + ":allow\n")}, "notes.txt:1"),
    "a base64-encoded address": ({"notes.txt": base64.b64encode(LINE.encode()).decode() + "\n"}, "notes.txt:1"),
    "a .gitleaksignore with fingerprints for the finding": (
        {"notes.txt": LINE, ".gitleaksignore": FINGERPRINTS},
        "notes.txt:1",
    ),
    "a .gitleaksignore directory": ({"notes.txt": LINE, ".gitleaksignore/fingerprints": FINGERPRINTS}, "notes.txt:1"),
    "a .gitleaksignore holding the value": ({".gitleaksignore": LINE}, ".gitleaksignore:1"),
    "a .gitleaksignore beside a file of the name a fixed rename used": (
        {".gitleaksignore": "x\n", ".gitleaksignore.scanned": LINE},
        ".gitleaksignore.scanned:1",
    ),
}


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

    def scan(self, *known: str) -> subprocess.CompletedProcess[str]:
        """Run the identity scan from the repository root, as CI does.

        Args:
            *known: the known-value list to add, if any.

        Returns:
            The finished scan.
        """
        return subprocess.run(
            [str(self.root / ".githooks" / "identity-scan.sh"), *known],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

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


class TestIdentityScan(InCheckout):
    """`.githooks/identity-scan.sh`, run from the repository root as CI runs it."""

    @pytest.mark.parametrize("files", CLEAN.values(), ids=CLEAN.keys())
    def test_a_clean_index_passes(self, files: dict[str, str]) -> None:
        """An index with no identity in it passes, and moving a clean .gitleaksignore aside costs nothing.

        Args:
            files: the files staged.
        """
        self.checkout.stage(files)

        run = self.checkout.scan()

        assert run.returncode == 0, output(run)

    @pytest.mark.parametrize(("files", "location"), REFUSED.values(), ids=REFUSED.keys())
    def test_a_staged_identity_is_refused(self, files: dict[str, str], location: str) -> None:
        """No exemption channel and no encoding hides a staged value from the scan.

        A refused .gitleaksignore is reported from wherever the scan moved it, so its location is matched
        by its ending.

        Args:
            files: the files staged.
            location: the `path:line` the refusal must name.
        """
        self.checkout.stage(files)

        run = self.checkout.scan()

        assert any(hit == location or hit.endswith(f"/{location}") for hit in reported(run)), output(run)

    def test_a_refusal_names_the_file_line_and_remedy(self) -> None:
        """A refusal says where the value is and what to do: the rule's description is its remedy."""
        rules = tomllib.loads((HOOKS / "identity.toml").read_text(encoding="utf-8"))["rules"]
        remedy = next(rule["description"] for rule in rules if rule["id"] == "identity-private-ipv4")
        self.checkout.stage({"notes.txt": "first line\n" + LINE})

        run = self.checkout.scan()

        assert run.returncode != 0, output(run)
        assert f"  notes.txt:2  {remedy}" in run.stdout.splitlines(), output(run)

    @pytest.mark.parametrize("text", [LINE, f"host {KNOWN}\n"], ids=["a pattern", "a known value"])
    def test_a_known_list_adds_to_the_patterns(self, text: str) -> None:
        """Given a known list, the scan refuses its values and every pattern still applies.

        Args:
            text: the staged content.
        """
        self.checkout.stage({"notes.txt": text})

        run = self.checkout.scan(str(self.checkout.root / "local" / "identity.toml"))

        assert "notes.txt:1" in reported(run), output(run)

    def test_a_newly_known_value_in_a_committed_file_is_refused(self) -> None:
        """A value added to the known list is checked against files already committed."""
        self.checkout.stage({"older.txt": f"host {LATER}\n"})
        self.checkout.git("commit", "-q", "--no-verify", "-m", "before it was known")
        self.checkout.known(KNOWN, LATER)

        run = self.checkout.scan(str(self.checkout.root / "local" / "identity.toml"))

        assert "older.txt:1" in reported(run), output(run)


class TestCommitHook(InCheckout):
    """`.githooks/pre-commit` runs the identity scan over what the commit contains, with the known values."""

    def test_a_clean_change_commits(self) -> None:
        """A change with no identity in it commits."""
        self.checkout.stage({"notes.txt": "nothing to see\n"})

        run = self.checkout.commit()

        assert run.returncode == 0, output(run)

    @pytest.mark.parametrize("text", [LINE, f"host {KNOWN}\n"], ids=["a pattern", "a known value"])
    def test_a_staged_identity_is_refused(self, text: str) -> None:
        """The hook scans with the patterns and the primary worktree's known values together.

        Args:
            text: the staged content.
        """
        self.checkout.stage({"notes.txt": text})

        run = self.checkout.commit()

        assert "notes.txt:1" in reported(run), output(run)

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
