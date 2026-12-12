"""The identity scan judges the index, so a clean working copy cannot pass a dirty commit."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCAN = ROOT / ".githooks" / "scrub-identity.py"

DIRTY = 'address = "192.168.1.42"\n'
CLEAN = 'address = "${KIOSK_HOST}"\n'

# A usable map, so a clean run is clean rather than PARTIAL: one row whose value
# appears in no file here.
MAP = "# identity map\n\n```identity\nhostname = kiosk-not-in-any-file\n```\n"


def git(repo: Path, *args: str) -> None:
    """Run git in `repo` and fail the test on a nonzero exit.

    Args:
        repo: the repository to run in.
        args: the git arguments.
    """
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A throwaway repository with an identity map and one clean staged file.

    Returns:
        The repository root.
    """
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "precheck@example.com")
    git(root, "config", "user.name", "precheck")
    (root / "local").mkdir()
    (root / "local" / "device-identity.md").write_text(MAP, encoding="utf-8")
    (root / "config.txt").write_text(CLEAN, encoding="utf-8")
    git(root, "add", "config.txt")
    return root


def scan(root: Path) -> subprocess.CompletedProcess:
    """Run the identity scan over `root`.

    Args:
        root: the repository to scan.

    Returns:
        The finished process.
    """
    return subprocess.run(
        [sys.executable, str(SCAN), "--check", str(root)], capture_output=True, text=True, check=False
    )


def test_a_clean_staged_file_passes(repo: Path) -> None:
    """The fixture itself must be a clean run, or the seeded cases prove nothing."""
    result = scan(repo)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "clean" in result.stdout


def test_a_staged_identifier_edited_out_of_the_working_tree_is_refused(repo: Path) -> None:
    """Stage the address, then edit the working copy back to clean without re-staging."""
    (repo / "config.txt").write_text(DIRTY, encoding="utf-8")
    git(repo, "add", "config.txt")
    (repo / "config.txt").write_text(CLEAN, encoding="utf-8")

    result = scan(repo)

    assert result.returncode == 1, "the scan read the working tree: a staged private IPv4 passed\n" + result.stdout
    assert "config.txt" in result.stdout
    assert "private IPv4" in result.stdout


def test_a_staged_identifier_deleted_from_the_working_tree_is_refused(repo: Path) -> None:
    """Stage the address, then delete the file from the working tree."""
    (repo / "config.txt").write_text(DIRTY, encoding="utf-8")
    git(repo, "add", "config.txt")
    (repo / "config.txt").unlink()

    result = scan(repo)

    assert result.returncode == 1, "the scan skipped the missing file: a staged private IPv4 passed\n" + result.stdout
    assert "config.txt" in result.stdout
    assert "private IPv4" in result.stdout
