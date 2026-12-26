"""The rotation tool refuses what it should before it reaches a key, a build or a board.

Each case runs the tool from a scratch checkout. `os.execvp`, which would replace the process with `uv run --locked
bench exec`, is a mock that records its argv, so a call reaching it is seen and no bench or coordinator is reached;
`kas-run.sh` is a mock that leaves a bundle where the tool looks for one, and debugfs is looked up through a mock of
`shutil.which`. The keygen case runs the real openssl.
"""

import os
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest
import rotate

CERT = "-----BEGIN CERTIFICATE-----\nCERT-new\n-----END CERTIFICATE-----\n"


class Replaced(Exception):  # noqa: N818
    """Raised by the `os.execvp` mock, which like the real call never returns."""


class TestRotate:
    """The refusals and the calls of every step, from a scratch checkout, with `kas-run.sh` a mock that leaves the bundle."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        """Make a scratch checkout with key directories for the old and the new key, and mock the calls out.

        Args:
            tmp_path: The scratch directory.
            monkeypatch: Points the tool at the checkout, sets the environment it reads and replaces the calls.
            capsys: Captures the output.
        """
        self.capsys = capsys
        self.monkeypatch = monkeypatch
        self.root = tmp_path / "checkout"
        self.root.mkdir()
        monkeypatch.chdir(self.root)
        monkeypatch.setattr(rotate, "ROOT", self.root)
        for name in ("old", "new"):
            (tmp_path / name).mkdir()
            (tmp_path / name / "signing.key.pem").write_text("KEY\n")
            (tmp_path / name / "signing.cert.pem").write_text(CERT)
        monkeypatch.setenv("OLD_KEYDIR", str(tmp_path / "old"))
        monkeypatch.setenv("MACHINE", "m")

        self.execs: list[tuple[str, list[str]]] = []
        monkeypatch.setattr(os, "execvp", self.execvp)

        self.kas_calls: list[list[str]] = []
        self.deploy = self.root / "build" / "tmp-m" / "deploy" / "images" / "m"
        self.deploy.mkdir(parents=True)
        self.real_run = subprocess.run
        monkeypatch.setattr(subprocess, "run", self.kas)

    def execvp(self, file: str, argv: list[str]) -> None:
        """Record the program and the whole argv, and stop the caller as a replaced process would be.

        Args:
            file: The program.
            argv: Its argument vector.

        Raises:
            Replaced: Always.
        """
        self.execs.append((file, list(argv)))
        raise Replaced

    def kas(self, argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[Any]:
        """Leave a bundle where the tool looks for one; any other command runs as it is.

        Args:
            argv: The command.
            **kwargs: The keyword arguments.

        Returns:
            The finished command.
        """
        if argv[0] != "tools/kas-run.sh":
            return self.real_run(argv, **cast("dict[str, Any]", kwargs))
        self.kas_calls.append(list(argv))
        (self.deploy / "update-bundle-m.raucb").write_text("")
        return subprocess.CompletedProcess(argv, 0)

    def run(self, argv: list[str]) -> tuple[int, str]:
        """Run the tool and report how it ended.

        Args:
            argv: The step and its arguments.

        Returns:
            The exit status and the error stream.
        """
        code = rotate.main(argv)
        return code, self.capsys.readouterr().err

    def test_the_usage_names_no_kas_config_argument(self) -> None:
        """The usage is printed without a kas-config argument."""
        _code, err = self.run([])

        assert "usage:" in err
        assert "kas-config" not in err

    @pytest.mark.parametrize(
        "argv", [[], ["frobnicate"], ["keygen"], ["keygen", "a", "b", "c"], ["build"], ["run", "onlyboard"]]
    )
    def test_a_bad_argument_count_or_unknown_step_exits_two_with_the_usage(self, argv: list[str]) -> None:
        """Exit 2 with the usage.

        Args:
            argv: The step and its arguments.
        """
        code, err = self.run(argv)

        assert code == 2
        assert "usage:" in err

    def test_keygen_refuses_to_overwrite_key_material_and_leaves_it_alone(self) -> None:
        """A directory already holding a key is refused, and its key stays empty with no certificate beside it."""
        taken = self.root / "taken"
        taken.mkdir()
        (taken / "signing.key.pem").write_text("")

        code, err = self.run(["keygen", str(taken)])

        assert code == 1
        assert "refusing to overwrite" in err
        assert (taken / "signing.key.pem").stat().st_size == 0
        assert not (taken / "signing.cert.pem").exists()

    def test_keygen_writes_a_pair_into_a_fresh_directory(self) -> None:
        """Both files are written by the real openssl, and not empty."""
        fresh = self.root.parent / "fresh"

        code, _err = self.run(["keygen", str(fresh)])

        assert code == 0
        assert (fresh / "signing.key.pem").stat().st_size > 0
        assert (fresh / "signing.cert.pem").stat().st_size > 0

    def test_build_refuses_the_same_directory_for_the_old_and_the_new_key(self) -> None:
        """The old and the new key directory are one directory."""
        code, err = self.run(["build", str(self.root.parent / "old")])

        assert code == 1
        assert "same directory" in err

    def test_build_refuses_a_new_keydir_without_its_signing_key_before_the_exec(self) -> None:
        """`bench exec` is never reached."""
        (self.root.parent / "nokeys").mkdir()

        code, err = self.run(["build", str(self.root.parent / "nokeys")])

        assert code == 1
        assert "signing.key.pem" in err
        assert self.execs == []

    def test_run_refuses_a_new_keydir_without_its_certificate_before_the_exec(self) -> None:
        """`bench exec` is never reached."""
        (self.root.parent / "nokeys").mkdir()

        code, err = self.run(["run", "some-board", str(self.root.parent / "nokeys")])

        assert code == 1
        assert "signing.cert.pem" in err
        assert self.execs == []

    def test_build_with_a_relative_new_keydir_execs_bench_exec_build_with_absolute_paths(self) -> None:
        """The new keydir and the output directory are absolute, whatever the directory the new keydir was given from."""
        with pytest.raises(Replaced):
            self.run(["build", "../new"])

        assert self.execs == [
            (
                "uv",
                [
                    *("uv", "run", "--locked", "bench", "exec", "build", "--"),
                    *("tools/rotate.py", "build-held", str(self.root.parent / "new"), f"{self.root}/build/rotation"),
                ],
            )
        ]

    def test_run_with_a_relative_new_keydir_execs_bench_exec_on_the_board_with_absolute_paths(self) -> None:
        """The new keydir and the bundles' directory are absolute."""
        (self.root / "build" / "rotation").mkdir(parents=True)
        for name in ("transition.raucb", "new-signed.raucb"):
            (self.root / "build" / "rotation" / name).write_text("")

        with pytest.raises(Replaced):
            self.run(["run", "some-board", "../new"])

        assert self.execs == [
            (
                "uv",
                [
                    *("uv", "run", "--locked", "bench", "exec", "some-board", "--"),
                    *("tools/rotate.py", "run-held", "some-board"),
                    *(str(self.root.parent / "new"), f"{self.root}/build/rotation"),
                ],
            )
        ]

    def test_a_missing_debugfs_fails_closed(self) -> None:
        """The baked keyring cannot be checked."""
        self.monkeypatch.setattr("shutil.which", lambda _name: None)

        code, err = self.run(["build-held", str(self.root.parent / "new"), str(self.root.parent / "out")])

        assert code == 1
        assert "debugfs missing" in err

    def test_with_a_debugfs_on_path_it_reaches_the_rootfs_check(self) -> None:
        """The next check is for the rootfs."""
        self.monkeypatch.setattr("shutil.which", lambda name: f"/mock/{name}")

        code, err = self.run(["build-held", str(self.root.parent / "new"), str(self.root.parent / "out")])

        assert code == 1
        assert "no rootfs at" in err

    def test_with_machine_m_it_builds_both_bundles_from_kiosk_m_yaml(self) -> None:
        """Both builds name `kiosk-m.yaml`, and there are two."""
        self.run(["build-held", str(self.root.parent / "new"), str(self.root.parent / "out")])

        assert len(self.kas_calls) == 2
        assert all(call[2].startswith("kiosk-m.yaml:") for call in self.kas_calls)
