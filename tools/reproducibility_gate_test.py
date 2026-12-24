"""The reproducibility gate refuses an image unless its software can be rebuilt from what is published.

The gate runs against real scratch git repositories, with a bare repository for `origin`; debugfs is a mock.
"""

import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import reproducibility_gate as gate
from command_mocks import ToolMocks, finished

SHA = "a" * 40


def git(cwd: Path, *args: str) -> str:
    """Run git in a scratch repository.

    Args:
        cwd: The repository.
        *args: The git arguments.

    Returns:
        The output.
    """
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class Repos:
    """A scratch repository with a bare `origin`, one commit pushed.

    Attributes:
        work: The working tree.
        origin: The bare repository.
        head: The commit HEAD names.
    """

    work: Path
    origin: Path
    head: str

    def __init__(self, base: Path) -> None:
        """Create both repositories.

        Args:
            base: The scratch directory.
        """
        self.origin = base / "origin.git"
        self.work = base / "work"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.work], check=True)
        git(self.work, "remote", "add", "origin", str(self.origin))
        self.commit("one")
        git(self.work, "push", "-q", "origin", "main")
        self.head = git(self.work, "rev-parse", "HEAD")

    def commit(self, name: str) -> None:
        """Commit a new file.

        Args:
            name: The file's name and the commit's message.
        """
        (self.work / name).write_text(name)
        git(self.work, "add", name)
        git(self.work, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", name)


@pytest.fixture
def repos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repos:
    """Make the repositories and work in the working tree.

    Args:
        tmp_path: The scratch directory.
        monkeypatch: Sets the working directory back afterwards.

    Returns:
        The repositories.
    """
    monkeypatch.chdir(tmp_path)
    scratch = Repos(tmp_path)
    monkeypatch.chdir(scratch.work)
    return scratch


def run_gate(*argv: str) -> int:
    """Run the gate from the current directory.

    Args:
        *argv: The gate's arguments.

    Returns:
        The exit status.
    """
    return gate.main(argv)


def image_with(tmp_path: Path, tool_mocks: ToolMocks, info: str) -> str:
    """Make an image whose /etc/buildinfo reads as given.

    Args:
        tmp_path: Holds the image file.
        tool_mocks: Gives debugfs its answer.
        info: What debugfs prints for /etc/buildinfo.

    Returns:
        The image path.
    """
    image = tmp_path / "rootfs.ext4"
    image.write_text("image")
    tool_mocks.answers["debugfs"] = lambda argv, _stdin: finished(argv, out=info)
    return str(image)


class TestArguments:
    """Exactly one mode flag is accepted, and the usage names it."""

    def test_help_prints_the_usage_and_exits_zero(self, capsys: pytest.CaptureFixture[str]) -> None:
        """A request for help is answered on standard output.

        Args:
            capsys: Captures the output.
        """
        assert run_gate("--help") == 0
        assert "--image <rootfs.ext4>" in capsys.readouterr().out

    @pytest.mark.parametrize(
        ("argv", "message"),
        [
            (["--bogus"], "unknown argument: --bogus"),
            (["--tree", "--image", "x"], "two mode flags given: --tree and --image"),
            ([], "no mode given"),
        ],
    )
    def test_a_bad_command_line_exits_two_with_the_usage(
        self, argv: list[str], message: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """An unknown flag, two modes and no mode each name the problem and print the usage.

        Args:
            argv: The command line.
            message: The first line printed.
            capsys: Captures the output.
        """
        assert run_gate(*argv) == 2
        err = capsys.readouterr().err
        assert err.startswith(message)
        assert "--tree" in err

    @pytest.mark.parametrize("argv", [["--image"], ["--image", ""]])
    def test_an_empty_image_path_is_refused(self, argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
        """The image mode needs a path; none, or an empty one, refuses.

        Args:
            argv: The command line.
            capsys: Captures the output.
        """
        assert run_gate(*argv) == 1
        assert capsys.readouterr().err == "REFUSING: --image was given an empty path\n"


class TestTree:
    """The tree must be clean and HEAD published."""

    def test_a_clean_pushed_tree_passes(self, repos: Repos, capsys: pytest.CaptureFixture[str]) -> None:
        """A clean tree whose HEAD origin holds passes and says so.

        Args:
            repos: The scratch repositories.
            capsys: Captures the output.
        """
        assert run_gate("--tree") == 0
        assert capsys.readouterr().out == (
            f"ok    working tree is clean\nok    HEAD ({repos.head}) is published on origin\n\nreproducibility gate passed\n"
        )

    def test_an_untracked_file_refuses(self, repos: Repos, capsys: pytest.CaptureFixture[str]) -> None:
        """The scope is the whole repository, untracked files included.

        Args:
            repos: The scratch repositories.
            capsys: Captures the output.
        """
        (repos.work / "stray").write_text("x")

        assert run_gate("--tree") == 1
        err = capsys.readouterr().err
        assert "the working tree is not clean" in err
        assert "        ?? stray\n        commit or stash these, then rebuild." in err
        assert err.endswith("\nreproducibility gate REFUSED\n")

    def test_an_unpushed_commit_refuses(self, repos: Repos, capsys: pytest.CaptureFixture[str]) -> None:
        """A HEAD that is on no origin ref cannot be checked out by anyone else.

        Args:
            repos: The scratch repositories.
            capsys: Captures the output.
        """
        repos.commit("two")
        head = git(repos.work, "rev-parse", "HEAD")

        assert run_gate("--tree") == 1
        assert f"HEAD is on no ref published to origin:\n        {head}\n" in capsys.readouterr().err

    def test_a_head_that_is_an_ancestor_of_an_origin_ref_is_published(self, repos: Repos) -> None:
        """An origin branch ahead of HEAD holds it.

        Args:
            repos: The scratch repositories.
        """
        repos.commit("two")
        git(repos.work, "push", "-q", "origin", "main")
        git(repos.work, "reset", "-q", "--hard", repos.head)

        assert run_gate("--tree") == 0

    def test_an_origin_ref_the_clone_does_not_hold_is_skipped(self, repos: Repos, tmp_path: Path) -> None:
        """The gate never fetches, so a remote commit it lacks does not prove HEAD published.

        Args:
            repos: The scratch repositories.
            tmp_path: Holds the second clone.
        """
        other = tmp_path / "other"
        subprocess.run(["git", "clone", "-q", str(repos.origin), str(other)], check=True)
        (other / "x").write_text("x")
        git(other, "add", "x")
        git(other, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "x")
        git(other, "push", "-q", "origin", "HEAD:refs/heads/side")
        repos.commit("two")

        assert run_gate("--tree") == 1

    def test_an_unreachable_origin_refuses(self, repos: Repos, capsys: pytest.CaptureFixture[str]) -> None:
        """The gate never assumes a commit is published.

        Args:
            repos: The scratch repositories.
            capsys: Captures the output.
        """
        shutil.rmtree(repos.origin)

        assert run_gate("--tree") == 1
        assert f"cannot reach origin -- cannot prove {repos.head} is published, so refusing" in capsys.readouterr().err

    def test_an_empty_origin_refuses(self, repos: Repos, tmp_path: Path) -> None:
        """An origin that lists nothing proves nothing.

        Args:
            repos: The scratch repositories.
            tmp_path: Holds the empty repository.
        """
        empty = tmp_path / "empty.git"
        subprocess.run(["git", "init", "-q", "--bare", str(empty)], check=True)
        git(repos.work, "remote", "set-url", "origin", str(empty))

        assert run_gate("--tree") == 1

    def test_outside_a_repository_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """With no repository there is nothing to attribute an image to.

        Args:
            tmp_path: A directory under no repository.
            monkeypatch: Moves into it and keeps git from finding a parent repository.
            capsys: Captures the output.
        """
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))

        assert run_gate("--tree") == 1
        assert "not inside a git repository" in capsys.readouterr().err

    def test_a_repository_without_a_commit_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A repository with no HEAD cannot name an image's commit.

        Args:
            tmp_path: Holds the repository.
            monkeypatch: Moves into it.
            capsys: Captures the output.
        """
        subprocess.run(["git", "init", "-q", str(tmp_path / "fresh")], check=True)
        monkeypatch.chdir(tmp_path / "fresh")

        assert run_gate("--tree") == 1
        assert capsys.readouterr().err == "REFUSING: this repository has no HEAD commit\n"


class TestImage:
    """The image's /etc/buildinfo must name HEAD."""

    def test_an_image_naming_head_passes(
        self, repos: Repos, tmp_path: Path, tool_mocks: ToolMocks, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The layer line's sha, after the branch, is compared with HEAD; carriage returns and the modified mark do not matter.

        Args:
            repos: The scratch repositories.
            tmp_path: Holds the image.
            tool_mocks: Gives debugfs its answer.
            capsys: Captures the output.
        """
        image = image_with(tmp_path, tool_mocks, f"other = x\r\nmeta-wisekiosk = main:{repos.head} -- modified\r\n")

        assert run_gate("--image", image) == 0
        assert f"ok    image names HEAD ({repos.head})\n" in capsys.readouterr().out
        assert tool_mocks.calls[-1] == ["debugfs", "-R", "cat /etc/buildinfo", image]

    @pytest.mark.parametrize(
        ("info", "message"),
        [
            ("", "no /etc/buildinfo in {image} -- this image cannot name the commit it was built from"),
            ("other = x\n", "has no meta-wisekiosk layer line"),
            ("meta-wisekiosk =\n", "has no meta-wisekiosk layer line"),
            ("meta-wisekiosk = main:abc\n", "the image records 'abc', not a 40-character sha"),
            (
                f"meta-wisekiosk = main:{SHA}\n",
                f"the image was not built from HEAD:\n        image: {SHA}\n        HEAD : ",
            ),
        ],
    )
    def test_an_image_that_does_not_name_head_refuses(
        self,
        repos: Repos,
        tmp_path: Path,
        tool_mocks: ToolMocks,
        capsys: pytest.CaptureFixture[str],
        info: str,
        message: str,
    ) -> None:
        """No record, no layer line, a short sha and another commit each refuse with their own reason.

        Args:
            repos: The scratch repositories.
            tmp_path: Holds the image.
            tool_mocks: Gives debugfs its answer.
            capsys: Captures the output.
            info: What debugfs prints.
            message: What the refusal says.
        """
        image = image_with(tmp_path, tool_mocks, info)

        assert run_gate("--image", image) == 1
        assert message.format(image=image) in capsys.readouterr().err

    def test_a_missing_image_refuses(self, repos: Repos, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """No file is nothing to attribute.

        Args:
            repos: The scratch repositories.
            tmp_path: Where the image would be.
            capsys: Captures the output.
        """
        missing = str(tmp_path / "none.ext4")

        assert run_gate("--image", missing) == 1
        assert f"no image artifact at {missing} -- nothing to attribute; build first" in capsys.readouterr().err

    def test_a_missing_debugfs_refuses(
        self, repos: Repos, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """An image that cannot be read is refused, not assumed.

        Args:
            repos: The scratch repositories.
            tmp_path: Holds the image.
            monkeypatch: Removes debugfs.
            capsys: Captures the output.
        """
        image = tmp_path / "rootfs.ext4"
        image.write_text("image")
        monkeypatch.setattr(shutil, "which", lambda _name: None)

        assert run_gate("--image", str(image)) == 1
        assert f"debugfs missing -- cannot read {image}; install e2fsprogs" in capsys.readouterr().err

    def test_a_dirty_tree_and_a_wrong_image_are_both_reported(
        self, repos: Repos, tmp_path: Path, tool_mocks: ToolMocks, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The gate reports every refusal, in order, and not only the first.

        Args:
            repos: The scratch repositories.
            tmp_path: Holds the image.
            tool_mocks: Gives debugfs its answer.
            capsys: Captures the output.
        """
        (repos.work / "stray").write_text("x")
        image = image_with(tmp_path, tool_mocks, "")

        assert run_gate("--image", image) == 1
        err = capsys.readouterr().err
        assert err.index("not clean") < err.index("no /etc/buildinfo")


def test_run_as_a_script_exits_with_the_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """The script's exit status is the gate's.

    Args:
        monkeypatch: Gives the script its command line.
    """
    monkeypatch.setattr(sys, "argv", [gate.__file__, "--help"])

    with pytest.raises(SystemExit) as raised:
        runpy.run_path(gate.__file__, run_name="__main__")

    assert raised.value.code == 0
