"""The rotation tool refuses what it should before it reaches a key, a build or a board.

Each case runs the tool from a scratch checkout. `kas`, `kiosk-ssh.sh` and `debugfs` are mocks of the commands
the tool runs, so no build and no board is reached: `kas` leaves a bundle where the tool looks for one,
`kiosk-ssh.sh` answers as a board that cannot be reached, and `debugfs` gives the keyring the case sets. debugfs is
looked up through a mock of `shutil.which`. The keygen case and the case that builds both bundles run the real openssl.
"""

import signal
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
import rotate

CERT = "-----BEGIN CERTIFICATE-----\nCERT-new\n-----END CERTIFICATE-----\n"


class TestRotate:
    """Every step's refusals and calls, from a scratch checkout, with a `kas` mock that leaves the bundle."""

    @pytest.fixture(autouse=True)
    def setup(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> Iterator[None]:
        """Make a scratch checkout with key directories for the old and the new key, and mock the calls out.

        Args:
            tmp_path: The scratch directory.
            monkeypatch: Points the tool at the checkout, sets the environment it reads and replaces the calls.
            capsys: Captures the output.

        Yields:
            None: once the tool's calls are mocked; the signal handlers it installs are put back after.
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

        self.kas_calls: list[list[str]] = []
        self.ssh_calls: list[list[str]] = []
        self.keyring = b""
        self.deploy = self.root / "build" / "tmp-m" / "deploy" / "images" / "m"
        self.deploy.mkdir(parents=True)
        self.real_run = subprocess.run
        monkeypatch.setattr(subprocess, "run", self.command)
        handlers = {signum: signal.getsignal(signum) for signum in (signal.SIGINT, signal.SIGTERM)}
        yield
        for signum, handler in handlers.items():
            signal.signal(signum, handler)

    def command(self, argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[Any]:
        """Mock the build, the board and debugfs; any other command runs as it is.

        Args:
            argv: The command.
            **kwargs: The keyword arguments.

        Returns:
            The finished command.
        """
        if argv[0] == "kas":
            self.kas_calls.append(list(argv))
            override = Path(argv[2].partition(":")[2])
            (self.deploy / "update-bundle-m.raucb").write_text(override.read_text())
            return subprocess.CompletedProcess(argv, 0)
        if argv[0] == "tools/kiosk-ssh.sh":
            self.ssh_calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 255, "", "")
        if argv[0] == "debugfs":
            return subprocess.CompletedProcess(argv, 0, self.keyring, b"")
        return self.real_run(argv, **cast("dict[str, Any]", kwargs))

    def run(self, argv: list[str]) -> tuple[int, str]:
        """Run the tool and report how it ended.

        Args:
            argv: The step and its arguments.

        Returns:
            The exit status and the error stream.
        """
        code = rotate.main(argv)
        return code, self.capsys.readouterr().err

    def has_debugfs(self) -> None:
        """Put a `debugfs` on the path the tool looks it up through."""
        self.monkeypatch.setattr("shutil.which", lambda name: f"/mock/{name}")

    def built_tree(self) -> None:
        """Make a new key pair in `../made` and a rootfs for the build to check; `debugfs` is on the path."""
        self.run(["keygen", "../made"])
        self.has_debugfs()
        (self.deploy / "core-image-base-m.rootfs.ext4").write_text("")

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

    def test_build_refuses_a_new_keydir_without_its_signing_key_before_building(self) -> None:
        """No build starts."""
        (self.root.parent / "nokeys").mkdir()

        code, err = self.run(["build", str(self.root.parent / "nokeys")])

        assert code == 1
        assert "signing.key.pem" in err
        assert self.kas_calls == []

    def test_run_refuses_a_new_keydir_without_its_certificate_before_reaching_the_board(self) -> None:
        """No command is sent to the board."""
        (self.root.parent / "nokeys").mkdir()

        code, err = self.run(["run", "some-board", str(self.root.parent / "nokeys")])

        assert code == 1
        assert "signing.cert.pem" in err
        assert self.ssh_calls == []

    def test_run_with_its_inputs_in_place_reaches_the_named_board(self) -> None:
        """The first command goes to the board it was given, and one that cannot be reached is refused."""
        (self.root / "build" / "rotation").mkdir(parents=True)
        for name in ("transition.raucb", "new-signed.raucb"):
            (self.root / "build" / "rotation" / name).write_text("")

        code, err = self.run(["run", "some-board", "../new"])

        assert self.ssh_calls == [["tools/kiosk-ssh.sh", "some-board", "true"]]
        assert code == 1
        assert "cannot reach some-board" in err

    def test_build_leaves_both_bundles_once_the_rootfs_bakes_the_new_cert(self) -> None:
        """Each build's bundle is in build/rotation, signed with the key its build was given."""
        self.built_tree()
        self.keyring = (self.root.parent / "made" / "signing.cert.pem").read_bytes()

        code, err = self.run(["build", "../made"])

        assert (code, err) == (0, "")
        signed_with = {
            name: (self.root / "build" / "rotation" / name).read_text()
            for name in ("new-signed.raucb", "transition.raucb")
        }
        assert "signing.key.pem" in signed_with["new-signed.raucb"], (
            "new-signed.raucb was not built signing with the new key"
        )
        assert "old.key.pem" in signed_with["transition.raucb"], (
            "transition.raucb was not built signing with the old key"
        )

    def test_build_leaves_no_bundle_where_the_rootfs_bakes_another_cert(self) -> None:
        """A build whose keyring is not the new cert leaves nothing for `run`, bundles of an earlier build included."""
        rotation = self.root / "build" / "rotation"
        rotation.mkdir(parents=True)
        for name in ("new-signed.raucb", "transition.raucb"):
            (rotation / name).write_text("from an earlier build")
        self.built_tree()

        code, err = self.run(["build", "../made"])

        assert code == 1
        assert "expected new cert" in err
        assert list((self.root / "build" / "rotation").glob("*.raucb")) == []

    def test_a_missing_debugfs_fails_closed(self) -> None:
        """The baked keyring cannot be checked."""
        self.monkeypatch.setattr("shutil.which", lambda _name: None)

        code, err = self.run(["build", str(self.root.parent / "new")])

        assert code == 1
        assert "debugfs missing" in err

    def test_with_a_debugfs_on_path_it_reaches_the_rootfs_check(self) -> None:
        """The next check is for the rootfs."""
        self.has_debugfs()

        code, err = self.run(["build", str(self.root.parent / "new")])

        assert code == 1
        assert "no rootfs at" in err

    def test_with_machine_m_it_builds_both_bundles_from_kiosk_m_yaml(self) -> None:
        """Both builds name `kiosk-m.yaml`, and there are two."""
        self.run(["build", str(self.root.parent / "new")])

        assert len(self.kas_calls) == 2
        assert all(call[2].startswith("kiosk-m.yaml:") for call in self.kas_calls)
