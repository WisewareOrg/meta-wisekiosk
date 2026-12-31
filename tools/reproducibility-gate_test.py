"""The reproducibility gate refuses an image that cannot be rebuilt from what is published.

The argument cases run `main` and stop before any git call. The tree cases run the real git in a scratch clone of a
scratch origin. The image cases run `check_image` with a `debugfs` mock on `PATH` that prints the build record the case
sets, so no filesystem image is read.
"""

import importlib.util
import os
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

TOOL = Path(__file__).with_name("reproducibility-gate.py")
OTHER_SHA = "0123456789abcdef0123456789abcdef01234567"


def _load() -> ModuleType:
    """Load the tool by path, since its name is not an identifier.

    Returns:
        The tool's module.
    """
    spec = importlib.util.spec_from_file_location("reproducibility_gate", TOOL)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = _load()


def git(cwd: Path, *args: str) -> str:
    """Run git in a scratch repository with an identity set.

    Args:
        cwd: The repository.
        *args: The git arguments.

    Returns:
        The output without its trailing newline.
    """
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
    )
    return done.stdout.rstrip("\n")


@pytest.mark.parametrize(
    ("argv", "code", "message"),
    [
        pytest.param(
            [], 2, "expected --image <rootfs.ext4>, got: nothing", id="no-arguments"
        ),
        pytest.param(
            ["--tree"],
            2,
            "expected --image <rootfs.ext4>, got: --tree",
            id="removed-tree-flag",
        ),
        pytest.param(
            ["--image"],
            2,
            "expected --image <rootfs.ext4>, got: --image",
            id="image-without-path",
        ),
        pytest.param(
            ["--image", "a", "b"],
            2,
            "expected --image <rootfs.ext4>, got: --image a b",
            id="two-paths",
        ),
        pytest.param(
            ["--image", ""], 1, "--image was given an empty path", id="empty-path"
        ),
        pytest.param(["--help"], 0, "--image <rootfs.ext4>", id="help"),
    ],
)
def test_the_arguments_are_one_image_path_and_nothing_else(
    argv: list[str], code: int, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Anything but `--image <path>` ends before the gate runs: exit 2 with the usage, 1 for an empty path, 0 for help.

    Args:
        argv: The arguments after the program's name.
        code: The exit status.
        message: What the output says.
        capsys: Captures the output.
    """
    assert gate.main(argv) == code

    out = capsys.readouterr()
    assert message in out.out + out.err, f"neither stream says {message!r}: {out}"


class TestTree:
    """The tree check against a scratch clone: clean and pushed passes, a dirty tree or an unpushed HEAD refuses."""

    @pytest.fixture(autouse=True)
    def setup(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Make a clone of a scratch origin with one pushed commit.

        Args:
            tmp_path: The scratch directory.
            monkeypatch: Runs the check from the clone.
            capsys: Captures the output.
        """
        self.capsys = capsys
        origin = tmp_path / "origin.git"
        subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True
        )
        self.repo = tmp_path / "clone"
        subprocess.run(
            ["git", "clone", "-q", str(origin), str(self.repo)],
            check=True,
            capture_output=True,
        )
        (self.repo / "f").write_text("1")
        git(self.repo, "add", "f")
        git(self.repo, "commit", "-q", "-m", "one")
        git(self.repo, "push", "-q", "origin", "HEAD:main")
        monkeypatch.chdir(self.repo)

    def head(self) -> str:
        """Name HEAD.

        Returns:
            The commit sha.
        """
        return git(self.repo, "rev-parse", "HEAD")

    def test_a_clean_pushed_tree_passes(self) -> None:
        """Neither check refuses."""
        refused = gate.check_tree(self.head())

        assert refused is False, self.capsys.readouterr().err

    def test_a_dirty_tree_is_refused_naming_the_file(self) -> None:
        """An uncommitted change refuses and the refusal lists the file."""
        (self.repo / "f").write_text("changed")

        refused = gate.check_tree(self.head())

        assert refused is True
        assert "the working tree is not clean" in self.capsys.readouterr().err

    def test_an_unpushed_head_is_refused(self) -> None:
        """A commit on no origin ref refuses."""
        (self.repo / "f").write_text("2")
        git(self.repo, "commit", "-q", "-am", "two")

        refused = gate.check_tree(self.head())

        assert refused is True
        assert "HEAD is on no ref published to origin" in self.capsys.readouterr().err


class TestImage:
    """The image check, with a `debugfs` mock that prints the build record the case sets."""

    @pytest.fixture(autouse=True)
    def setup(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Put a `debugfs` mock first on `PATH` and an image file to name.

        Args:
            tmp_path: The scratch directory.
            monkeypatch: Sets `PATH`.
            capsys: Captures the output.
        """
        self.capsys = capsys
        self.record = tmp_path / "buildinfo"
        mock = tmp_path / "bin" / "debugfs"
        mock.parent.mkdir()
        mock.write_text(f'#!/bin/sh\ncat "{self.record}"\n')
        mock.chmod(0o755)
        monkeypatch.setenv("PATH", f"{mock.parent}{os.pathsep}{os.environ['PATH']}")
        self.image = tmp_path / "rootfs.ext4"
        self.image.write_text("")

    @pytest.mark.parametrize(
        ("record", "message"),
        [
            pytest.param(
                f"meta-wisekiosk = main:{OTHER_SHA}\n",
                "the image was not built from HEAD",
                id="another-sha",
            ),
            pytest.param(
                "meta-wisekiosk = main:dirty\n", "not a 40-character sha", id="no-sha"
            ),
            pytest.param(
                "meta-other = main:" + OTHER_SHA + "\n",
                "no meta-wisekiosk layer line",
                id="no-layer",
            ),
            pytest.param("", "no /etc/buildinfo", id="no-record"),
        ],
    )
    def test_an_image_that_does_not_name_head_is_refused(
        self, record: str, message: str
    ) -> None:
        """The refusal says why.

        Args:
            record: What the image's build record holds.
            message: What the refusal says.
        """
        self.record.write_text(record)

        refused = gate.check_image(str(self.image), "f" * 40)

        assert refused is True
        assert message in self.capsys.readouterr().err

    def test_an_image_naming_head_passes(self) -> None:
        """The image's recorded commit is HEAD."""
        self.record.write_text(f"meta-wisekiosk = main:{'f' * 40}\n")

        refused = gate.check_image(str(self.image), "f" * 40)

        assert refused is False, self.capsys.readouterr().err

    def test_a_missing_image_is_refused(self) -> None:
        """No file at the path."""
        refused = gate.check_image(str(self.image.with_name("absent")), "f" * 40)

        assert refused is True
        assert "no image artifact" in self.capsys.readouterr().err
