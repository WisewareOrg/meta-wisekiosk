"""The rotation tool refuses what it should before it reaches a key, a build or a board, and drives the install as stated.

Every command it runs (openssl, debugfs, kas-run, kiosk-ssh, kiosk-install, `uv`) is a mock, and the board is a
mock that models two slots and a baked keyring. No key is generated and nothing runs on a board.
"""

import os
import runpy
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
import rotate
from command_mocks import PopenMock, SubprocessMocks, ToolMocks, finished

NEW_CERT = "CERT-new\n"
OLD_CERT = "CERT-old\n"


def pem(*names: str) -> str:
    """Make a keyring holding certificates the openssl mock reads.

    Args:
        *names: The certificates' fingerprints.

    Returns:
        The keyring text.
    """
    return "".join(f"-----BEGIN CERTIFICATE-----\nCERT-{name}\n-----END CERTIFICATE-----\n" for name in names)


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make a scratch checkout the tool runs in, with key directories for the old and the new key.

    Args:
        tmp_path: The scratch directory.
        monkeypatch: Points the tool at the checkout and clears the environment it reads.

    Returns:
        The checkout.
    """
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr(rotate, "ROOT", root)
    for name, cert in (("old", OLD_CERT), ("new", NEW_CERT)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "signing.key.pem").write_text("KEY\n")
        (tmp_path / name / "signing.cert.pem").write_text(cert)
    monkeypatch.delenv("OLD_KEYDIR", raising=False)
    monkeypatch.delenv("MACHINE", raising=False)
    return root


@pytest.fixture
def popens(monkeypatch: pytest.MonkeyPatch) -> list[PopenMock]:
    """Mock `subprocess.Popen`: each command started is recorded and ends with status 0 unless the test says otherwise.

    Args:
        monkeypatch: Replaces `subprocess.Popen`.

    Returns:
        The commands started, in order.
    """
    started: list[PopenMock] = []

    def start(argv: list[str], **_kwargs: object) -> PopenMock:
        """Start a mock command.

        Args:
            argv: The command's words.
            **_kwargs: The `Popen` keyword arguments, unused.

        Returns:
            The command.
        """
        started.append(PopenMock(argv))
        return started[-1]

    monkeypatch.setattr(subprocess, "Popen", start)
    return started


@pytest.fixture
def handlers(monkeypatch: pytest.MonkeyPatch) -> dict[int, Any]:
    """Record the signal handlers the tool installs, installing none.

    Args:
        monkeypatch: Replaces `signal.signal`.

    Returns:
        The handler for each signal number.
    """
    installed: dict[int, Any] = {}
    monkeypatch.setattr(signal, "signal", lambda signum, handler: installed.__setitem__(signum, handler))
    return installed


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the tool and report how it ended.

    Args:
        argv: The step and its arguments.
        capsys: Captures the output.

    Returns:
        The exit status, standard output and error stream.
    """
    code = rotate.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


class TestUsage:
    """A bad step or argument count exits 2 with the usage, in every step."""

    @pytest.mark.parametrize(
        "argv",
        [
            [],
            ["frobnicate"],
            ["keygen"],
            ["keygen", "a", "b", "c"],
            ["build"],
            ["run", "onlyboard"],
            ["build-held", "x"],
        ]
        + [["run-held", "a", "b"]],
    )
    def test_the_usage_is_printed(self, checkout: Path, capsys: pytest.CaptureFixture[str], argv: list[str]) -> None:
        """Nothing is run and nothing is written.

        Args:
            checkout: The scratch checkout.
            capsys: Captures the output.
            argv: The step and its arguments.
        """
        code, out, err = run(argv, capsys)

        assert (code, out) == (2, "")
        assert err.startswith("usage: rotate.py keygen <outdir> [common-name]\n")
        assert "kas-config" not in err


class TestKeygen:
    """The new pair goes into a fresh directory only."""

    def test_a_pair_is_written_into_a_fresh_directory(
        self, checkout: Path, tool_mocks: ToolMocks, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The directory is private, the key is readable by its owner alone, and the CN follows the directory's name.

        Args:
            checkout: The scratch checkout.
            tool_mocks: Mocks openssl.
            capsys: Captures the output.
        """
        outdir = checkout / "keys" / "kiosk-demo"

        code, out, _err = run(["keygen", str(outdir)], capsys)

        assert code == 0
        modes = [
            stat.S_IMODE(path.stat().st_mode)
            for path in (outdir, outdir / "signing.key.pem", outdir / "signing.cert.pem")
        ]
        assert modes == [0o700, 0o600, 0o644]
        assert out.splitlines() == [
            "generated RAUC signing pair:",
            f"  key  : {outdir}/signing.key.pem",
            f"  cert : {outdir}/signing.cert.pem",
            "  CN   : WiseKiosk Signing Key demo",
            "  sha256 fingerprint: CERT-generated",
        ]
        request = tool_mocks.calls[0]
        assert request[:7] == ["openssl", "req", "-x509", "-newkey", "rsa:4096", "-nodes", "-keyout"]
        assert request[request.index("-days") + 1 :] == [
            "3650",
            "-sha256",
            "-subj",
            "/CN=WiseKiosk Signing Key demo/O=WiseKiosk/C=US",
        ]

    def test_a_given_name_is_the_cn_and_an_empty_one_is_not(
        self, checkout: Path, tool_mocks: ToolMocks, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """An empty name reads as none given.

        Args:
            checkout: The scratch checkout.
            tool_mocks: Mocks openssl.
            capsys: Captures the output.
        """
        run(["keygen", str(checkout / "a"), "Given Name"], capsys)
        run(["keygen", str(checkout / "b/"), ""], capsys)

        assert [call[call.index("-subj") + 1] for call in tool_mocks.calls if call[1] == "req"] == [
            "/CN=Given Name/O=WiseKiosk/C=US",
            "/CN=WiseKiosk Signing Key b/O=WiseKiosk/C=US",
        ]

    @pytest.mark.parametrize("held", ["signing.key.pem", "signing.cert.pem"])
    def test_existing_key_material_is_refused_and_left_alone(
        self, checkout: Path, tool_mocks: ToolMocks, capsys: pytest.CaptureFixture[str], held: str
    ) -> None:
        """Either file is enough to refuse, and openssl is not run.

        Args:
            checkout: The scratch checkout.
            tool_mocks: Mocks openssl.
            capsys: Captures the output.
            held: The file already there.
        """
        taken = checkout / "taken"
        taken.mkdir()
        (taken / held).write_text("")

        code, _out, err = run(["keygen", str(taken)], capsys)

        assert code == 1
        assert err.startswith(f"refusing to overwrite existing key material in {taken}\n  (")
        assert [path.name for path in taken.iterdir()] == [held]
        assert tool_mocks.calls == []

    def test_a_failed_openssl_ends_the_run_with_its_status(
        self, checkout: Path, tool_mocks: ToolMocks, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """No permission is changed and nothing is reported.

        Args:
            checkout: The scratch checkout.
            tool_mocks: Gives openssl a failure.
            capsys: Captures the output.
        """
        tool_mocks.answers["openssl"] = lambda argv, _stdin: finished(argv, 4)

        assert run(["keygen", str(checkout / "k")], capsys) == (4, "", "")


class TestBuild:
    """`build` validates before it runs anything on the builder's place."""

    @pytest.fixture(autouse=True)
    def setup(
        self, checkout: Path, monkeypatch: pytest.MonkeyPatch, popens: list[PopenMock], handlers: dict[int, Any]
    ) -> None:
        """Set the environment a `just rotate build` gives.

        Args:
            checkout: The scratch checkout.
            monkeypatch: Sets the environment.
            popens: Records what is started.
            handlers: Keeps the real signal handlers.
        """
        self.checkout = checkout
        self.popens = popens
        monkeypatch.setenv("OLD_KEYDIR", str(checkout.parent / "old"))
        monkeypatch.setenv("MACHINE", "m")

    @pytest.mark.parametrize("unset", ["OLD_KEYDIR", "MACHINE"])
    def test_an_unset_variable_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], unset: str
    ) -> None:
        """Both variables are needed.

        Args:
            monkeypatch: Unsets one.
            capsys: Captures the output.
            unset: The variable to unset.
        """
        monkeypatch.delenv(unset)

        code, _out, err = run(["build", str(self.checkout.parent / "new")], capsys)

        assert (code, err) == (1, "OLD_KEYDIR and MACHINE must be set -- run 'just rotate build <new-keydir>'\n")
        assert self.popens == []

    @pytest.mark.parametrize(
        ("directory", "name", "message"),
        [
            ("new", "signing.key.pem", "no signing.key.pem in {new}"),
            ("new", "signing.cert.pem", "no signing.cert.pem in {new}"),
            ("old", "signing.key.pem", "current fleet key not found ({old}/signing.key.pem) -- set OLD_KEYDIR"),
            ("old", "signing.cert.pem", "current fleet cert not found ({old}/signing.cert.pem) -- set OLD_KEYDIR"),
        ],
    )
    def test_a_missing_key_file_is_refused_before_the_exec(
        self, capsys: pytest.CaptureFixture[str], directory: str, name: str, message: str
    ) -> None:
        """Each of the four files is looked for, and `bench exec` is never started.

        Args:
            capsys: Captures the output.
            directory: Whose file goes missing.
            name: The file.
            message: What the tool prints.
        """
        new, old = self.checkout.parent / "new", self.checkout.parent / "old"
        (self.checkout.parent / directory / name).unlink()

        code, _out, err = run(["build", str(new)], capsys)

        assert (code, err) == (1, message.format(new=new, old=old) + "\n")
        assert self.popens == []

    def test_the_same_directory_for_the_old_and_the_new_key_is_refused(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A symlink to the old directory is the same directory.

        Args:
            capsys: Captures the output.
        """
        old = self.checkout.parent / "old"
        alias = self.checkout.parent / "alias"
        alias.symlink_to(old)

        code, _out, err = run(["build", str(alias)], capsys)

        assert code == 1
        assert "refusing: new keydir and old keydir are the same directory\n" in err
        assert f"  both resolve to {old}\n" in err
        assert self.popens == []

    def test_a_valid_call_runs_bench_exec_with_absolute_paths(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A relative new keydir and a relative old one are given absolute, and the exit status is bench's.

        Args:
            monkeypatch: Gives the old key directory relative.
            capsys: Captures the output.
        """
        monkeypatch.setenv("OLD_KEYDIR", "../old")
        monkeypatch.setattr(rotate, "exec_held", lambda command: self.popens.append(PopenMock(command, 5)) or 5)

        code, _out, _err = run(["build", "../new"], capsys)

        new = self.checkout.parent / "new"
        assert code == 5
        assert self.popens[0].argv == [
            "build",
            "--",
            "tools/rotate.py",
            "build-held",
            str(new),
            f"{self.checkout}/build/rotation",
        ]
        assert os.environ["OLD_KEYDIR"] == str(self.checkout.parent / "old")


class TestExecHeld:
    """`bench exec` runs under `uv`, and a signal stops it."""

    def test_it_runs_uv_bench_exec_and_returns_its_status(
        self, popens: list[PopenMock], handlers: dict[int, Any]
    ) -> None:
        """The place and the command follow `bench exec`.

        Args:
            popens: Records what is started.
            handlers: Records the handlers.
        """
        assert rotate.exec_held(["board", "--", "cmd"]) == 0
        assert popens[0].argv == ["uv", "run", "--locked", "bench", "exec", "board", "--", "cmd"]
        assert not popens[0].terminated

    def test_a_signal_stops_what_is_still_running(
        self, monkeypatch: pytest.MonkeyPatch, popens: list[PopenMock], handlers: dict[int, Any]
    ) -> None:
        """The interrupt arrives while it waits; the handler ends the call and `bench exec` is stopped.

        Args:
            monkeypatch: Interrupts the wait.
            popens: Records what is started.
            handlers: Records the handlers.
        """

        def interrupted(argv: list[str], **kwargs: object) -> PopenMock:
            """Start a command whose wait is interrupted.

            Args:
                argv: The command.
                **kwargs: The keyword arguments.

            Returns:
                The command.
            """
            child = PopenMock(argv)
            child.wait_error = SystemExit(143)
            popens.append(child)
            return child

        monkeypatch.setattr(subprocess, "Popen", interrupted)

        with pytest.raises(SystemExit) as raised:
            rotate.exec_held(["board"])

        assert raised.value.code == 143
        assert popens[0].terminated
        assert set(handlers) == {signal.SIGINT, signal.SIGTERM}

    def test_the_handler_turns_a_signal_into_an_exit(self) -> None:
        """The exit status is 128 plus the signal, as a shell reports it."""
        with pytest.raises(SystemExit) as raised:
            rotate.terminate(signal.SIGTERM, None)

        assert raised.value.code == 143


class TestRun:
    """`run` validates before it runs anything on the board's place."""

    @pytest.fixture(autouse=True)
    def setup(self, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Give the checkout its bundles and record the exec.

        Args:
            checkout: The scratch checkout.
            monkeypatch: Replaces the exec.
        """
        self.checkout = checkout
        (checkout / "build" / "rotation").mkdir(parents=True)
        for name in ("transition.raucb", "new-signed.raucb"):
            (checkout / "build" / "rotation" / name).write_text("")
        self.commands: list[list[str]] = []
        monkeypatch.setattr(rotate, "exec_held", lambda command: self.commands.append(list(command)) or 0)

    def test_a_new_keydir_without_its_certificate_is_refused(self, capsys: pytest.CaptureFixture[str]) -> None:
        """The certificate is what the board is checked against.

        Args:
            capsys: Captures the output.
        """
        empty = self.checkout.parent / "empty"
        empty.mkdir()

        code, _out, err = run(["run", "some-board", str(empty)], capsys)

        assert (code, err) == (1, f"no signing.cert.pem in {empty}\n")
        assert self.commands == []

    @pytest.mark.parametrize("name", ["transition.raucb", "new-signed.raucb"])
    def test_a_missing_bundle_is_refused(self, capsys: pytest.CaptureFixture[str], name: str) -> None:
        """Both bundles must have been built.

        Args:
            capsys: Captures the output.
            name: The missing bundle.
        """
        (self.checkout / "build" / "rotation" / name).unlink()

        code, _out, err = run(["run", "some-board", str(self.checkout.parent / "new")], capsys)

        assert (code, err) == (
            1,
            f"missing {self.checkout}/build/rotation/{name} -- run: just rotate build <new-keydir>\n",
        )
        assert self.commands == []

    def test_a_valid_call_runs_on_the_board_with_absolute_paths(self, capsys: pytest.CaptureFixture[str]) -> None:
        """A relative new keydir is given absolute, and the board's name is given twice.

        Args:
            capsys: Captures the output.
        """
        code, _out, _err = run(["run", "some-board", "../new"], capsys)

        new = self.checkout.parent / "new"
        assert code == 0
        assert self.commands == [
            [
                "some-board",
                "--",
                "tools/rotate.py",
                "run-held",
                "some-board",
                str(new),
                f"{self.checkout}/build/rotation",
            ]
        ]


class TestBuildHeld:
    """The step run under the build hold builds both bundles and ships them only once the keyring is verified."""

    @pytest.fixture(autouse=True)
    def setup(
        self,
        checkout: Path,
        monkeypatch: pytest.MonkeyPatch,
        run_mocks: SubprocessMocks,
        tool_mocks: ToolMocks,
    ) -> None:
        """Mock kas-run, which leaves a bundle where the tool looks, and the built rootfs.

        Args:
            checkout: The scratch checkout.
            monkeypatch: Sets the environment and debugfs's presence.
            run_mocks: Mocks kas-run.
            tool_mocks: Mocks openssl and debugfs.
        """
        self.checkout, self.run_mocks = checkout, run_mocks
        monkeypatch.setenv("OLD_KEYDIR", str(checkout.parent / "old"))
        monkeypatch.setenv("MACHINE", "m")
        monkeypatch.setattr("shutil.which", lambda name: f"/mock/{name}")
        self.deploy = checkout / "build" / "tmp-m" / "deploy" / "images" / "m"
        self.deploy.mkdir(parents=True)
        (self.deploy / "core-image-base-m.rootfs.ext4").write_text(pem("new"))
        self.kas_status = 0
        self.leaves_bundle = True

        def kas(argv: list[str], _kwargs: dict[str, object]) -> subprocess.CompletedProcess[Any]:
            """Build a bundle.

            Args:
                argv: The command.
                _kwargs: The keyword arguments, unused.

            Returns:
                The finished command.
            """
            link = self.deploy / "update-bundle-m.raucb"
            link.unlink(missing_ok=True)
            if self.leaves_bundle:
                link.write_text(argv[2])
            return finished(argv, self.kas_status)

        run_mocks.answers["tools/kas-run.sh"] = kas
        self.args = ["build-held", str(checkout.parent / "new"), str(checkout.parent / "out")]

    def test_both_bundles_are_built_checked_and_shipped(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Each build gets its signing pair, and the staged keys are private.

        Args:
            capsys: Captures the output.
        """
        code, out, _err = run(self.args, capsys)

        out_dir = self.checkout.parent / "out"
        assert code == 0
        assert [call[1:] for call in self.run_mocks.calls] == [
            ["shell", "kiosk-m.yaml:build/rotation/override-endstate.yaml", "-c", "bitbake update-bundle"],
            ["shell", "kiosk-m.yaml:build/rotation/override-transition.yaml", "-c", "bitbake update-bundle"],
        ]
        assert (out_dir / "new-signed.raucb").read_text() == "kiosk-m.yaml:build/rotation/override-endstate.yaml"
        assert (out_dir / "transition.raucb").read_text() == "kiosk-m.yaml:build/rotation/override-transition.yaml"
        stage = self.checkout / "build" / "rotation" / "keydir"
        assert {path.name: stat.S_IMODE(path.stat().st_mode) for path in stage.iterdir()} == {
            "signing.key.pem": 0o600,
            "signing.cert.pem": 0o644,
            "old.key.pem": 0o600,
            "old.cert.pem": 0o644,
        }
        assert stat.S_IMODE(stage.stat().st_mode) == 0o700
        assert out.splitlines() == [
            "== build A: end-state bundle (new keyring, NEW-signed)",
            "== build B: transition bundle (new keyring, OLD-signed)",
            "verified: rootfs keyring == new cert (CERT-new)",
            "",
            "built:",
            f"  {out_dir}/new-signed.raucb   (NEW-signed; the end state)",
            f"  {out_dir}/transition.raucb   (OLD-signed; install first on an old-key device)",
            f"next: just rotate run <board> {self.checkout.parent / 'new'}",
        ]

    def test_the_override_names_the_signing_pair_and_always_bakes_the_new_cert(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The two kas files differ only in the pair that signs.

        Args:
            capsys: Captures the output.
        """
        run(self.args, capsys)

        build = self.checkout / "build" / "rotation"
        end_state = (build / "override-endstate.yaml").read_text()
        transition = (build / "override-transition.yaml").read_text()
        assert end_state.startswith("header:\n  version: 20\nlocal_conf_header:\n  zz-rauc-rotation: |\n")
        assert '    AUTONOMOS_RAUC_KEY_DIR = "${TOPDIR}/rotation/keydir"\n' in end_state
        assert 'AUTONOMOS_RAUC_KEY_FILE = "signing.key.pem"' in end_state
        assert 'AUTONOMOS_RAUC_KEY_FILE = "old.key.pem"' in transition
        assert 'AUTONOMOS_RAUC_CERT_FILE = "old.cert.pem"' in transition
        assert transition.endswith('    AUTONOMOS_RAUC_KEYRING_FILE = "signing.cert.pem"\n')

    def test_a_failed_build_ends_the_run_with_its_status_and_ships_nothing(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The first build's failure stops the second.

        Args:
            capsys: Captures the output.
        """
        self.kas_status = 9

        code, _out, _err = run(self.args, capsys)

        assert code == 9
        assert len(self.run_mocks.calls) == 1
        assert not (self.checkout.parent / "out").exists()

    def test_a_build_that_leaves_no_bundle_is_refused(self, capsys: pytest.CaptureFixture[str]) -> None:
        """A build that exits 0 without a bundle is a failure.

        Args:
            capsys: Captures the output.
        """
        self.leaves_bundle = False

        code, _out, err = run(self.args, capsys)

        assert (code, err) == (
            1,
            f"build A produced no bundle at {self.deploy.relative_to(self.checkout)}/update-bundle-m.raucb\n",
        )

    def test_the_second_build_must_leave_a_bundle_too(self, capsys: pytest.CaptureFixture[str]) -> None:
        """The first build's bundle does not stand in for the second's.

        Args:
            capsys: Captures the output.
        """
        calls = self.run_mocks.answers["tools/kas-run.sh"]

        def second_leaves_none(argv: list[str], kwargs: dict[str, object]) -> subprocess.CompletedProcess[Any]:
            """Build the first bundle and none after it.

            Args:
                argv: The command.
                kwargs: The keyword arguments.

            Returns:
                The finished command.
            """
            self.leaves_bundle = len(self.run_mocks.calls) == 1
            return calls(argv, kwargs)

        self.run_mocks.answers["tools/kas-run.sh"] = second_leaves_none

        code, _out, err = run(self.args, capsys)

        assert code == 1
        assert err.startswith("build B produced no bundle at ")

    def test_a_missing_debugfs_fails_closed_and_ships_nothing(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The baked keyring cannot be checked, so the bundles are not shipped.

        Args:
            monkeypatch: Removes debugfs.
            capsys: Captures the output.
        """
        monkeypatch.setattr("shutil.which", lambda _name: None)

        code, _out, err = run(self.args, capsys)

        assert (code, err) == (1, "FAIL: debugfs missing -- cannot check the baked keyring\n")
        assert not (self.checkout.parent / "out").exists()

    def test_a_missing_rootfs_is_refused(self, capsys: pytest.CaptureFixture[str]) -> None:
        """With debugfs present, the next check is the rootfs.

        Args:
            capsys: Captures the output.
        """
        (self.deploy / "core-image-base-m.rootfs.ext4").unlink()

        code, _out, err = run(self.args, capsys)

        assert code == 1
        assert err.startswith(
            "FAIL: no rootfs at build/tmp-m/deploy/images/m/core-image-base-m.rootfs.ext4 -- cannot check"
        )

    @pytest.mark.parametrize(("keyring", "shown"), [(pem("other"), "CERT-other"), ("junk\n", "unreadable")])
    def test_a_rootfs_that_does_not_bake_the_new_cert_is_refused(
        self, capsys: pytest.CaptureFixture[str], keyring: str, shown: str
    ) -> None:
        """A key override that did not apply must not be deployed, and nothing is shipped.

        Args:
            capsys: Captures the output.
            keyring: What the rootfs bakes.
            shown: What the tool says it found.
        """
        (self.deploy / "core-image-base-m.rootfs.ext4").write_text(keyring)

        code, _out, err = run(self.args, capsys)

        assert code == 1
        assert err == (
            f"FAIL: rootfs keyring is {shown}, expected new cert CERT-new\n"
            "the key override did not apply -- do NOT deploy these bundles.\n"
        )
        assert not (self.checkout.parent / "out").exists()


class FakeBoard:
    """A board as the tool sees it through kiosk-ssh: two slots, a baked keyring, and a boot id.

    Installing a bundle stages the new keyring; a reboot boots the other slot with it, unless the board is stuck.

    Attributes:
        slot: The booted slot.
        keyring: The fingerprints of the certificates baked into the booted slot.
        reachable: Whether `true` runs on it.
        stuck: Whether a reboot leaves it on the same slot.
        outage_polls: How many boot-id reads fail after a reboot; None means it never comes back.
        calls: The commands run on it, in order.
    """

    slot: str
    keyring: list[str]
    reachable: bool
    stuck: bool
    outage_polls: int | None
    calls: list[str]

    def __init__(self, keyring: list[str]) -> None:
        """Start on slot A.

        Args:
            keyring: The fingerprints baked into the booted slot.
        """
        self.slot = "A"
        self.keyring = keyring
        self.staged: list[str] = []
        self.reachable = True
        self.keyring_readable = True
        self.stuck = False
        self.outage_polls: int | None = 2
        self.clock_set = True
        self.calls: list[str] = []
        self.boot = 1
        self.down = 0

    def __call__(self, argv: list[str], _kwargs: dict[str, object]) -> subprocess.CompletedProcess[Any]:
        """Run one command on the board.

        Args:
            argv: The command words: kiosk-ssh, the place and the command line.
            _kwargs: The keyword arguments, unused.

        Returns:
            The finished command.
        """
        command = argv[2]
        self.calls.append(command)
        if command == "true":
            return subprocess.CompletedProcess(argv, 0 if self.reachable else 255, "", None)
        if command == "cat /etc/rauc/keyring.pem":
            return subprocess.CompletedProcess(argv, 0 if self.keyring_readable else 1, pem(*self.keyring), None)
        if command == "rauc status --output-format=shell":
            return subprocess.CompletedProcess(
                argv, 0, f"RAUC_X='1'\nRAUC_SYSTEM_BOOTED_BOOTNAME='{self.slot}'\n", None
            )
        if command.startswith("date -u -s"):
            return subprocess.CompletedProcess(argv, 0 if self.clock_set else 1, "", None)
        if command == "systemctl reboot":
            self.reboot()
            return subprocess.CompletedProcess(argv, 255, "", None)
        assert command == "cat /proc/sys/kernel/random/boot_id", command
        if self.down:
            self.down -= 1
            return subprocess.CompletedProcess(argv, 255, "", None)
        return subprocess.CompletedProcess(argv, 0, f"boot-{self.boot}\n", None)

    def reboot(self) -> None:
        """Boot again, into the other slot with what was installed unless stuck."""
        self.boot += 1
        self.down = self.outage_polls if self.outage_polls is not None else 10**9
        if not self.stuck:
            self.slot = "B" if self.slot == "A" else "A"
            self.keyring = self.staged or self.keyring


class TestRunHeld:
    """The install on a board: two phases, each checked, and an interrupt stops the install."""

    @pytest.fixture(autouse=True)
    def setup(
        self,
        checkout: Path,
        run_mocks: SubprocessMocks,
        tool_mocks: ToolMocks,
        popens: list[PopenMock],
        handlers: dict[int, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Put a board behind kiosk-ssh and a clock that moves when the tool sleeps.

        Args:
            checkout: The scratch checkout.
            run_mocks: Mocks kiosk-ssh.
            tool_mocks: Mocks openssl.
            popens: Records the installs.
            handlers: Keeps the real signal handlers.
            monkeypatch: Replaces the clock.
        """
        self.checkout, self.popens, self.handlers = checkout, popens, handlers
        self.board = FakeBoard(["old"])
        self.install_status = 0
        run_mocks.answers["tools/kiosk-ssh.sh"] = self.board
        self.now = 1000.0
        monkeypatch.setattr(time, "time", lambda: self.now)
        monkeypatch.setattr(time, "sleep", lambda seconds: setattr(self, "now", self.now + seconds))
        bundles = checkout / "build" / "rotation"
        self.args = ["run-held", "place", str(checkout.parent / "new"), str(bundles)]
        monkeypatch.setattr(subprocess, "Popen", self.start_install)

    def start_install(self, argv: list[str], **kwargs: object) -> PopenMock:
        """Start an install, staging the new keyring on the board as a real one would.

        Args:
            argv: The command's words.
            **kwargs: The keyword arguments.

        Returns:
            The install.
        """
        assert kwargs["stdin"] == subprocess.DEVNULL
        child = PopenMock(argv, self.install_status)
        self.popens.append(child)
        self.board.staged = ["new"]
        return child

    def test_a_board_on_the_old_key_is_taken_through_both_phases(self, capsys: pytest.CaptureFixture[str]) -> None:
        """The transition bundle goes first, then the end-state bundle, each followed by a reboot and a keyring check.

        Args:
            capsys: Captures the output.
        """
        code, out, _err = run(self.args, capsys)

        bundles = self.checkout / "build" / "rotation"
        assert code == 0
        assert [child.argv for child in self.popens] == [
            ["tools/kiosk-install.py", "place", str(bundles / "transition.raucb")],
            ["tools/kiosk-install.py", "place", str(bundles / "new-signed.raucb")],
        ]
        assert out.splitlines()[:3] == [
            "device place: booted slot A, trusts CERT-old",
            "target new fp    : CERT-new",
            "=== phase 1: transition bundle (new keyring, OLD-signed) -> inactive slot",
        ]
        assert "phase 1 OK: slot A -> B, device now trusts the new key (CERT-new)" in out
        assert out.splitlines()[-2:] == [
            "rotation complete on place: booted slot A, both slots trust the new key (CERT-new)",
            "the old key is now retired on this device.",
        ]
        assert out.count("back after ") == 2
        assert sum(call.startswith("date -u -s '") for call in self.board.calls) == 2
        assert set(self.handlers) == {signal.SIGINT, signal.SIGTERM}

    def test_a_board_that_already_trusts_the_new_key_skips_the_first_phase(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Only the end-state bundle is installed.

        Args:
            capsys: Captures the output.
        """
        self.board.keyring = ["new"]

        code, out, _err = run(self.args, capsys)

        assert code == 0
        assert len(self.popens) == 1
        assert "device already trusts the new key on the booted slot; skipping phase 1\n" in out
        assert "phase 1" not in out.replace("skipping phase 1", "")

    def test_a_board_trusting_the_new_key_beside_another_is_refused(self, capsys: pytest.CaptureFixture[str]) -> None:
        """The keyring must be exactly the new certificate.

        Args:
            capsys: Captures the output.
        """
        self.board.keyring = ["new", "old"]

        code, _out, err = run(self.args, capsys)

        assert code == 1
        assert err == (
            "!! the keyring on place is CERT-new with 2 certificate(s); want exactly CERT-new.\n"
            "!! recover with: just kiosk-rollback place, then tools/kiosk-ssh.sh place 'systemctl reboot'\n"
        )
        assert self.popens == []

    def test_an_unreachable_board_is_refused(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Nothing is read or installed.

        Args:
            capsys: Captures the output.
        """
        self.board.reachable = False

        code, _out, err = run(self.args, capsys)

        assert (code, err) == (1, "cannot reach place through tools/kiosk-ssh.sh\n")
        assert self.board.calls == ["true"]

    def test_a_keyring_that_cannot_be_read_ends_the_run_quietly(self, capsys: pytest.CaptureFixture[str]) -> None:
        """The status is 1 and nothing is installed.

        Args:
            capsys: Captures the output.
        """
        self.board.keyring_readable = False

        assert run(self.args, capsys) == (1, "", "")
        assert self.popens == []

    def test_a_clock_that_cannot_be_set_ends_the_run_before_the_install(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The board's refusal is the run's status.

        Args:
            capsys: Captures the output.
        """
        self.board.clock_set = False

        code, _out, _err = run(self.args, capsys)

        assert code == 1
        assert self.popens == []

    def test_a_failed_install_ends_the_run_with_its_status(self, capsys: pytest.CaptureFixture[str]) -> None:
        """No reboot follows it.

        Args:
            capsys: Captures the output.
        """
        self.install_status = 3

        code, _out, _err = run(self.args, capsys)

        assert code == 3
        assert "systemctl reboot" not in self.board.calls

    def test_a_transition_slot_that_does_not_boot_is_refused(self, capsys: pytest.CaptureFixture[str]) -> None:
        """A rollback to the old slot leaves the device safe, and the run says so.

        Args:
            capsys: Captures the output.
        """
        self.board.stuck = True

        code, _out, err = run(self.args, capsys)

        assert code == 1
        assert err.startswith("!! transition slot did not boot: device is back on slot A (still trusts the old key).\n")
        assert len(self.popens) == 1

    def test_a_phase_one_board_with_the_wrong_keyring_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A slot that booted but trusts another key does not pass the phase.

        Args:
            monkeypatch: Makes the install stage the wrong keyring.
            capsys: Captures the output.
        """

        def stage_other(argv: list[str], **kwargs: object) -> PopenMock:
            """Start an install that stages the wrong keyring.

            Args:
                argv: The command's words.
                **kwargs: The keyword arguments.

            Returns:
                The install.
            """
            child = self.start_install(argv, **kwargs)
            self.board.staged = ["other"]
            return child

        monkeypatch.setattr(subprocess, "Popen", stage_other)
        code, _out, err = run(self.args, capsys)

        assert code == 1
        assert err.startswith("!! the keyring on place is CERT-other with 1 certificate(s); want exactly CERT-new.\n")

    def test_an_end_state_slot_that_does_not_boot_is_refused(self, capsys: pytest.CaptureFixture[str]) -> None:
        """The second slot was never confirmed, so the old key is not retired.

        Args:
            capsys: Captures the output.
        """
        self.board.keyring = ["new"]
        self.board.stuck = True

        code, _out, err = run(self.args, capsys)

        assert code == 1
        assert err.startswith("!! end-state slot did not boot: device rolled back to slot A (trusts the new key).\n")
        assert "do NOT\n" in err

    def test_a_board_that_does_not_come_back_is_refused_after_300_seconds(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The wait polls every five seconds and ends once it is past 300.

        Args:
            capsys: Captures the output.
        """
        self.board.outage_polls = None

        code, _out, err = run(self.args, capsys)

        assert (code, err) == (1, "!! place did not come back in 300s\n")
        assert self.now - 1000.0 >= 300

    def test_an_interrupt_stops_the_install_it_started(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The install in progress is asked to stop before the run ends.

        Args:
            monkeypatch: Interrupts the wait.
        """
        original = self.start_install

        def interrupted(argv: list[str], **kwargs: object) -> PopenMock:
            """Start an install whose wait is interrupted.

            Args:
                argv: The command's words.
                **kwargs: The keyword arguments.

            Returns:
                The install.
            """
            child = original(argv, **kwargs)
            child.wait_error = SystemExit(130)
            return child

        monkeypatch.setattr(subprocess, "Popen", interrupted)
        with pytest.raises(SystemExit) as raised:
            rotate.main(self.args)

        assert raised.value.code == 130
        assert self.popens[0].terminated

    def test_the_booted_slot_is_read_from_the_matching_line_alone(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Other lines are dropped and what follows the closing quote is kept, as the substitution leaves it.

        Args:
            monkeypatch: Gives the board's answer.
        """
        held = rotate.HeldRun("place", Path("/new"), Path("/bundles"))
        shown = "A='1'\nRAUC_SYSTEM_BOOTED_BOOTNAME='rootfs.1' tail\n"
        monkeypatch.setattr(held, "ssh", lambda _command, **_kw: subprocess.CompletedProcess([], 0, shown, None))

        assert held.boot_slot() == "rootfs.1 tail"


def test_run_as_a_script_exits_with_the_status(monkeypatch: pytest.MonkeyPatch, checkout: Path) -> None:
    """The script's exit status is the tool's.

    Args:
        monkeypatch: Gives the script its command line.
        checkout: Gives the script a root to run in.
    """
    monkeypatch.setattr(sys, "argv", [rotate.__file__])

    with pytest.raises(SystemExit) as raised:
        runpy.run_path(rotate.__file__, run_name="__main__")

    assert raised.value.code == 2
