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


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make a scratch checkout the tool runs in, with key directories for the old and the new key.

    Args:
        tmp_path: The scratch directory.
        monkeypatch: Points the tool at the checkout and sets the environment it reads.

    Returns:
        The checkout.
    """
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr(rotate, "ROOT", root)
    for name in ("old", "new"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "signing.key.pem").write_text("KEY\n")
        (tmp_path / name / "signing.cert.pem").write_text(CERT)
    monkeypatch.setenv("OLD_KEYDIR", str(tmp_path / "old"))
    monkeypatch.setenv("MACHINE", "m")
    return root


class Replaced(Exception):  # noqa: N818
    """Raised by the `os.execvp` mock, which like the real call never returns."""


@pytest.fixture
def execs(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, list[str]]]:
    """Mock `os.execvp`, recording the program and the whole argv it is given.

    Args:
        monkeypatch: Replaces the call.

    Returns:
        The calls made, in order.
    """
    calls: list[tuple[str, list[str]]] = []

    def execvp(file: str, argv: list[str]) -> None:
        """Record the call and stop the caller as a replaced process would be.

        Args:
            file: The program.
            argv: Its argument vector.

        Raises:
            Replaced: Always.
        """
        calls.append((file, list(argv)))
        raise Replaced

    monkeypatch.setattr(os, "execvp", execvp)
    return calls


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    """Run the tool and report how it ended.

    Args:
        argv: The step and its arguments.
        capsys: Captures the output.

    Returns:
        The exit status and the error stream.
    """
    code = rotate.main(argv)
    return code, capsys.readouterr().err


def test_the_usage_names_no_kas_config_argument(checkout: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The usage is printed without a kas-config argument.

    Args:
        checkout: The scratch checkout.
        capsys: Captures the output.
    """
    _code, err = run([], capsys)

    assert "usage:" in err
    assert "kas-config" not in err


@pytest.mark.parametrize(
    "argv", [[], ["frobnicate"], ["keygen"], ["keygen", "a", "b", "c"], ["build"], ["run", "onlyboard"]]
)
def test_a_bad_argument_count_or_unknown_step_exits_two_with_the_usage(
    checkout: Path, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    """Exit 2 with the usage.

    Args:
        checkout: The scratch checkout.
        capsys: Captures the output.
        argv: The step and its arguments.
    """
    code, err = run(argv, capsys)

    assert code == 2
    assert "usage:" in err


def test_keygen_refuses_to_overwrite_key_material_and_leaves_it_alone(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A directory already holding a key is refused, and its key stays empty with no certificate beside it.

    Args:
        checkout: The scratch checkout.
        capsys: Captures the output.
    """
    taken = checkout / "taken"
    taken.mkdir()
    (taken / "signing.key.pem").write_text("")

    code, err = run(["keygen", str(taken)], capsys)

    assert code == 1
    assert "refusing to overwrite" in err
    assert (taken / "signing.key.pem").stat().st_size == 0
    assert not (taken / "signing.cert.pem").exists()


def test_keygen_writes_a_pair_into_a_fresh_directory(checkout: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Both files are written by the real openssl, and not empty.

    Args:
        checkout: The scratch checkout.
        capsys: Captures the output.
    """
    fresh = checkout.parent / "fresh"

    code, _err = run(["keygen", str(fresh)], capsys)

    assert code == 0
    assert (fresh / "signing.key.pem").stat().st_size > 0
    assert (fresh / "signing.cert.pem").stat().st_size > 0


def test_build_refuses_the_same_directory_for_the_old_and_the_new_key(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The old and the new key directory are one directory.

    Args:
        checkout: The scratch checkout.
        capsys: Captures the output.
    """
    code, err = run(["build", str(checkout.parent / "old")], capsys)

    assert code == 1
    assert "same directory" in err


def test_build_refuses_a_new_keydir_without_its_signing_key_before_the_exec(
    checkout: Path, execs: list[tuple[str, list[str]]], capsys: pytest.CaptureFixture[str]
) -> None:
    """`bench exec` is never reached.

    Args:
        checkout: The scratch checkout.
        execs: The `bench exec` calls.
        capsys: Captures the output.
    """
    (checkout.parent / "nokeys").mkdir()

    code, err = run(["build", str(checkout.parent / "nokeys")], capsys)

    assert code == 1
    assert "signing.key.pem" in err
    assert execs == []


def test_run_refuses_a_new_keydir_without_its_certificate_before_the_exec(
    checkout: Path, execs: list[tuple[str, list[str]]], capsys: pytest.CaptureFixture[str]
) -> None:
    """`bench exec` is never reached.

    Args:
        checkout: The scratch checkout.
        execs: The `bench exec` calls.
        capsys: Captures the output.
    """
    (checkout.parent / "nokeys").mkdir()

    code, err = run(["run", "some-board", str(checkout.parent / "nokeys")], capsys)

    assert code == 1
    assert "signing.cert.pem" in err
    assert execs == []


def test_build_with_a_relative_new_keydir_execs_bench_exec_build_with_absolute_paths(
    checkout: Path, execs: list[tuple[str, list[str]]], capsys: pytest.CaptureFixture[str]
) -> None:
    """The new keydir and the output directory are absolute, whatever the directory the new keydir was given from.

    Args:
        checkout: The scratch checkout.
        execs: The `bench exec` calls.
        capsys: Captures the output.
    """
    with pytest.raises(Replaced):
        run(["build", "../new"], capsys)

    assert execs == [
        (
            "uv",
            [
                *("uv", "run", "--locked", "bench", "exec", "build", "--"),
                *("tools/rotate.py", "build-held", str(checkout.parent / "new"), f"{checkout}/build/rotation"),
            ],
        )
    ]


def test_run_with_a_relative_new_keydir_execs_bench_exec_on_the_board_with_absolute_paths(
    checkout: Path, execs: list[tuple[str, list[str]]], capsys: pytest.CaptureFixture[str]
) -> None:
    """The new keydir and the bundles' directory are absolute.

    Args:
        checkout: The scratch checkout.
        execs: The `bench exec` calls.
        capsys: Captures the output.
    """
    (checkout / "build" / "rotation").mkdir(parents=True)
    for name in ("transition.raucb", "new-signed.raucb"):
        (checkout / "build" / "rotation" / name).write_text("")

    with pytest.raises(Replaced):
        run(["run", "some-board", "../new"], capsys)

    assert execs == [
        (
            "uv",
            [
                *("uv", "run", "--locked", "bench", "exec", "some-board", "--"),
                *("tools/rotate.py", "run-held", "some-board"),
                *(str(checkout.parent / "new"), f"{checkout}/build/rotation"),
            ],
        )
    ]


class TestBuildHeld:
    """The step run under the build hold, with `kas-run.sh` a mock that leaves the bundle the tool looks for."""

    @pytest.fixture(autouse=True)
    def kas_calls(self, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
        """Mock `kas-run.sh`, recording its words and leaving the bundle.

        Args:
            checkout: The scratch checkout.
            monkeypatch: Replaces the call.

        Returns:
            The calls made, in order.
        """
        calls: list[list[str]] = []
        deploy = checkout / "build" / "tmp-m" / "deploy" / "images" / "m"
        deploy.mkdir(parents=True)

        real_run = subprocess.run

        def kas(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[Any]:
            """Leave a bundle where the tool looks for one; any other command runs as it is.

            Args:
                argv: The command.
                **kwargs: The keyword arguments.

            Returns:
                The finished command.
            """
            if argv[0] != "tools/kas-run.sh":
                return real_run(argv, **cast("dict[str, Any]", kwargs))
            calls.append(list(argv))
            (deploy / "update-bundle-m.raucb").write_text("")
            return subprocess.CompletedProcess(argv, 0)

        monkeypatch.setattr(subprocess, "run", kas)
        return calls

    def test_a_missing_debugfs_fails_closed(
        self, checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The baked keyring cannot be checked.

        Args:
            checkout: The scratch checkout.
            monkeypatch: Removes debugfs.
            capsys: Captures the output.
        """
        monkeypatch.setattr("shutil.which", lambda _name: None)

        code, err = run(["build-held", str(checkout.parent / "new"), str(checkout.parent / "out")], capsys)

        assert code == 1
        assert "debugfs missing" in err

    def test_with_a_debugfs_on_path_it_reaches_the_rootfs_check(
        self, checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The next check is for the rootfs.

        Args:
            checkout: The scratch checkout.
            monkeypatch: Gives debugfs a path.
            capsys: Captures the output.
        """
        monkeypatch.setattr("shutil.which", lambda name: f"/mock/{name}")

        code, err = run(["build-held", str(checkout.parent / "new"), str(checkout.parent / "out")], capsys)

        assert code == 1
        assert "no rootfs at" in err

    def test_with_machine_m_it_builds_both_bundles_from_kiosk_m_yaml(
        self, checkout: Path, kas_calls: list[list[str]], capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Both builds name `kiosk-m.yaml`, and there are two.

        Args:
            checkout: The scratch checkout.
            kas_calls: The `kas-run.sh` calls.
            capsys: Captures the output.
        """
        run(["build-held", str(checkout.parent / "new"), str(checkout.parent / "out")], capsys)

        assert len(kas_calls) == 2
        assert all(call[2].startswith("kiosk-m.yaml:") for call in kas_calls)
