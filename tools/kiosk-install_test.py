"""Unit test for kiosk-install.py: an install to a place, end to end against a mock board.

The mock board is a `kiosk-ssh.sh` beside the tool, called as `kiosk-ssh.sh <place> <command>`: it answers the
reads and leaves the streaming commands sleeping. `docker`, `curl`, `ps` and the reproducibility gate are mocks
too, and each mock records its calls in a log the cases read. A `flock`, an `ssh` and a `getent` on `PATH` record
their calls, since an install takes no host lock and resolves no address: the place the bench holds serialises
installs.

To watch a case fail, seed the tool: end `install` with `return 3` for "ends normally"; delete the `clear_pstore`
call, or call it twice, for "clears the board's pstore once"; add a write to `record_ftrace`, `watchdog_thresh` or
`set_ftrace_filter` to an ssh command for "arms no recorder"; leave out the `terminate` of a stream for "leaves no
streaming ssh"; add a `flock` or a `getent` call for "takes no host lock" and "resolves no address".
"""

import importlib.util
import os
import runpy
import signal
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

TOOL = Path(__file__).with_name("kiosk-install.py")
PLACE = "board-one"


def _load() -> ModuleType:
    """Load the tool by path, since its name is not an identifier.

    Returns:
        The tool's module.
    """
    spec = importlib.util.spec_from_file_location("kiosk_install", TOOL)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


kiosk_install = _load()

BOARD_MOCK = """#!/bin/sh
for cmd; do :; done
echo "kiosk-ssh $(printf '%s' "$*" | tr '\\n' ' ' | cut -c1-400)" >> "$MOCK_LOG"
if [ -n "$MOCK_FAIL_ON" ]; then
    case "$cmd" in *"$MOCK_FAIL_ON"*) exit 7 ;; esac
fi
case "$cmd" in
    *'dmesg -w'*|*'journalctl -f'*|*'while true'*)
        echo "line from stream"
        echo $$ >> "$MOCK_STATE/streams"
        exec sleep 600 ;;
    *fw_printenv*)
        if [ -e "$MOCK_STATE/installed" ] && [ -z "$MOCK_STALE" ]; then
            printf 'BOOT_ORDER=B A\\nBOOT_A_LEFT=0\\nBOOT_B_LEFT=3\\nBooted from: rootfs.0 (A)\\n'
        else
            printf 'BOOT_ORDER=A B\\nBOOT_A_LEFT=3\\nBOOT_B_LEFT=3\\nBooted from: rootfs.0 (A)\\n'
        fi ;;
    *'date +%s'*) echo $(($(date +%s) - ${MOCK_SKEW:-0})) ;;
    *SSH_CLIENT*) echo "${MOCK_ADDR-local}" ;;
    *boot_id*)
        n=$(cat "$MOCK_STATE/boot_calls" 2>/dev/null || echo 0)
        echo $((n + 1)) > "$MOCK_STATE/boot_calls"
        if [ "$n" -eq 0 ]; then echo bootid; else
            case "$MOCK_BOOT_AFTER" in same) echo bootid ;; new) echo bootid2 ;; *) exit 255 ;; esac
        fi ;;
    *'rauc install'*)
        i=0
        while [ "$(wc -l < "$MOCK_STATE/streams" 2>/dev/null || echo 0)" -lt 3 ] && [ "$i" -lt 200 ]; do
            sleep 0.05
            i=$((i + 1))
        done
        touch "$MOCK_STATE/installed"
        exit "${MOCK_RAUC_RC:-0}" ;;
    *'rm -f'*) echo cleared ;;
    *'for f in /sys/fs/pstore'*) echo "== /sys/fs/pstore/dmesg-ramoops-0" ;;
    *) echo ok ;;
esac
"""

DOCKER_MOCK = """#!/bin/sh
echo "docker $*" >> "$MOCK_LOG"
case " $MOCK_FAIL " in *" $1 "*|*" $2 "*) exit 1 ;; esac
case "$1" in
    run) echo cid ;;
    port) [ -n "$MOCK_NOPORT" ] || printf '0.0.0.0:5555\\n[::]:5555\\n' ;;
    exec) cat > /dev/null ;;
    ps) printf '%s' "$MOCK_PS" ;;
esac
exit 0
"""

PS_MOCK = """#!/bin/sh
[ "$2" = 111 ]
"""

CURL_MOCK = """#!/bin/sh
exit "${MOCK_CURL_RC:-0}"
"""

GATE_MOCK = """#!/bin/sh
exit "${MOCK_GATE_RC:-0}"
"""

BANNED_MOCK = """#!/bin/sh
echo "$(basename "$0") $*" >> "$MOCK_BANNED"
exit 255
"""

BEFORE = "BOOT_ORDER=A B\nBOOT_A_LEFT=3\nBOOT_B_LEFT=3\nBooted from: rootfs.0 (A)"


class Rig:
    """A scratch checkout holding the tool's mocks, and the way to run the tool against them.

    Attributes:
        root: the scratch directory.
        log: what the mocks recorded of their calls.
        banned: what the mocks of the calls an install must not make recorded.
        bundle: a bundle on this host.
    """

    root: Path
    log: Path
    banned: Path
    bundle: Path

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Write the mocks and point the tool at them.

        Args:
            root: the scratch directory.
            monkeypatch: sets the environment and the tool's directory.
        """
        self.root = root
        self.log = root / "log"
        self.banned = root / "banned"
        self.bundle = root / "bundle.raucb"
        tools = root / "co" / "tools"
        tools.mkdir(parents=True)
        (root / "bin").mkdir()
        (root / "state").mkdir()
        self.log.touch()
        self.bundle.touch()
        self._script(tools / "kiosk-ssh.sh", BOARD_MOCK)
        self._script(tools / "reproducibility_gate.py", GATE_MOCK)
        for name, text in (("docker", DOCKER_MOCK), ("ps", PS_MOCK), ("curl", CURL_MOCK)):
            self._script(root / "bin" / name, text)
        for name in ("ssh", "flock", "getent"):
            self._script(root / "bin" / name, BANNED_MOCK)
        monkeypatch.setenv("PATH", f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("MOCK_LOG", str(self.log))
        monkeypatch.setenv("MOCK_BANNED", str(self.banned))
        monkeypatch.setenv("MOCK_STATE", str(root / "state"))
        monkeypatch.setattr(kiosk_install, "TOOLS", tools)
        monkeypatch.setattr(kiosk_install, "sleep", lambda _seconds: None)
        monkeypatch.chdir(root)
        self._monkeypatch = monkeypatch

    @staticmethod
    def _script(path: Path, text: str) -> None:
        """Write an executable script.

        Args:
            path: where it goes.
            text: its text.
        """
        path.write_text(text)
        path.chmod(0o755)

    def mock(self, **variables: str) -> None:
        """Set what the mocks do.

        Args:
            **variables: environment variables the mocks read, by name.
        """
        for name, value in variables.items():
            self._monkeypatch.setenv(name, value)

    def clock(self, step: float) -> None:
        """Make the tool's clock advance by `step` seconds each time it is read.

        Args:
            step: the seconds per read.
        """
        reads = iter(range(1000))
        self._monkeypatch.setattr(kiosk_install, "monotonic", lambda: next(reads) * step)

    def install(self, *argv: str) -> int:
        """Run the tool.

        Args:
            *argv: its arguments; the place and the bundle if none are given.

        Returns:
            Its exit status.
        """
        return kiosk_install.main(list(argv) if argv else [PLACE, str(self.bundle)])

    def calls(self) -> list[str]:
        """Read the mocks' log.

        Returns:
            Its lines.
        """
        return self.log.read_text().splitlines()

    def streams(self) -> list[int]:
        """Read the pids of the streaming commands the mock board started.

        Returns:
            The pids.
        """
        path = self.root / "state" / "streams"
        return [int(word) for word in path.read_text().split()] if path.exists() else []


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    """Give a scratch checkout, and put back the SIGTERM handler the tool sets.

    Args:
        tmp_path: the scratch directory.
        monkeypatch: sets the environment and the tool's directory.

    Yields:
        Rig: the scratch checkout.
    """
    handler = signal.getsignal(signal.SIGTERM)
    yield Rig(tmp_path, monkeypatch)
    signal.signal(signal.SIGTERM, handler)


class TestInstall:
    """An install to a place, from the gate to the slot check."""

    def test_the_call_ends_normally(self, rig: Rig, capsys: pytest.CaptureFixture[str]) -> None:
        """A good install exits 0, shows both slot states and says how to reboot.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        status = rig.install()

        shown = capsys.readouterr().out
        assert status == 0
        assert shown.index("== before") < shown.index("== installing") < shown.index("== after")
        assert f"== serving {rig.bundle} at http://local:5555/bundle.raucb" in shown
        assert f"Now: uv run --locked bench exec {PLACE} -- tools/kiosk-ssh.sh {PLACE} 'systemctl reboot'" in shown
        assert "== clock: device epoch" in shown
        assert "WARNING" not in shown

    def test_every_call_to_the_board_names_the_place(self, rig: Rig) -> None:
        """No command reaches a board but the place it was given.

        Args:
            rig: the mocks.
        """
        rig.install()

        board_calls = [line for line in rig.calls() if line.startswith("kiosk-ssh ")]
        assert board_calls
        assert all(line.startswith(f"kiosk-ssh {PLACE} ") for line in board_calls)

    def test_it_clears_the_boards_pstore_once(self, rig: Rig) -> None:
        """Both records are removed, in one call, before the install.

        Args:
            rig: the mocks.
        """
        rig.install()

        calls = rig.calls()
        cleared = [n for n, line in enumerate(calls) if "rm -f /sys/fs/pstore/dmesg-ramoops-* /sys/fs/pstore/" in line]
        installed = [n for n, line in enumerate(calls) if "rauc install http://local:5555/bundle.raucb" in line]
        assert len(cleared) == 1
        assert "/sys/fs/pstore/ftrace-ramoops-0" in calls[cleared[0]]
        assert installed
        assert cleared[0] < installed[0]

    def test_it_arms_no_recorder(self, rig: Rig) -> None:
        """No command writes to a kernel tracer's switch.

        Args:
            rig: the mocks.
        """
        rig.install()

        assert not any(
            word in line for line in rig.calls() for word in ("record_ftrace", "watchdog_thresh", "set_ftrace")
        )

    def test_no_streaming_ssh_is_left_after_it_ends(self, rig: Rig, capsys: pytest.CaptureFixture[str]) -> None:
        """The three streams are stopped, stamped, and their ends noted.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        rig.install()

        captured = capsys.readouterr()
        assert len(rig.streams()) == 3
        for pid in rig.streams():
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
        for tag in ("kernel", "journal", "stats"):
            assert f"[{tag}] line from stream" in captured.out
            assert f"[{tag}] session ended" in captured.err
        assert "capture started" in captured.err
        assert "capture stopped" in captured.err

    def test_it_takes_no_host_lock_and_resolves_no_address(self, rig: Rig) -> None:
        """No `flock`, `ssh` or `getent` is called: the place the bench holds serialises installs.

        Args:
            rig: the mocks.
        """
        rig.install()

        assert not rig.banned.exists()

    def test_the_bundle_server_is_labelled_with_the_installs_pid_and_stopped(self, rig: Rig) -> None:
        """The container carries its owner's pid for the next install to find, and ends with the install.

        Args:
            rig: the mocks.
        """
        rig.install()

        calls = rig.calls()
        assert any(
            f"--label kiosk-install.pid={os.getpid()} " in line for line in calls if line.startswith("docker run")
        )
        assert calls.count("docker stop cid") == 1

    def test_a_bundle_given_by_a_link_is_served_by_its_real_name(self, rig: Rig) -> None:
        """The server and the copy into it name the bundle by the file the link leads to.

        Args:
            rig: the mocks.
        """
        link = rig.root / "link.raucb"
        link.symlink_to(rig.bundle)

        status = rig.install(PLACE, "link.raucb")

        assert status == 0
        assert any(line.endswith(" sh bundle.raucb") for line in rig.calls() if line.startswith("docker exec"))

    def test_a_clock_off_by_more_than_an_hour_is_reported(self, rig: Rig, capsys: pytest.CaptureFixture[str]) -> None:
        """The skew is shown with the reason it matters, and the install goes on.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        rig.mock(MOCK_SKEW="7200")

        status = rig.install()

        shown = capsys.readouterr().out
        assert status == 0
        assert "WARNING: device clock off by 72" in shown
        assert "clock persistence may have failed" in shown

    def test_a_clock_ahead_by_more_than_an_hour_is_reported(self, rig: Rig, capsys: pytest.CaptureFixture[str]) -> None:
        """A negative skew warns too.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        rig.mock(MOCK_SKEW="-7200")

        rig.install()

        assert "WARNING: device clock off by -72" in capsys.readouterr().out

    def test_a_dead_servers_container_is_removed_and_a_live_ones_left(self, rig: Rig) -> None:
        """A server whose owner `ps` cannot see is removed, and one it can see is not.

        Args:
            rig: the mocks.
        """
        rig.mock(MOCK_PS="idalive 111\niddead 222\nidsolo\n")

        rig.install()

        removed = [line for line in rig.calls() if line.startswith("docker rm")]
        assert removed == ["docker rm -f iddead", "docker rm -f idsolo"]

    def test_the_image_is_pulled_when_it_is_not_there(self, rig: Rig) -> None:
        """A missing image is pulled, and the install goes on.

        Args:
            rig: the mocks.
        """
        rig.mock(MOCK_FAIL="inspect")

        status = rig.install()

        assert status == 0
        assert f"docker pull -q {kiosk_install.NGINX_IMAGE}" in rig.calls()

    def test_the_image_is_not_pulled_when_it_is_there(self, rig: Rig) -> None:
        """A present image is used as it is.

        Args:
            rig: the mocks.
        """
        rig.install()

        assert not any(line.startswith("docker pull") for line in rig.calls())


class TestRefusals:
    """Each step that fails ends the install with its message and exit status, and cleans up."""

    @pytest.mark.parametrize(
        ("variables", "message", "server_stopped"),
        [
            ({"MOCK_ADDR": ""}, "the board did not report its ssh client address", False),
            ({"MOCK_FAIL": "inspect pull"}, f"could not pull {kiosk_install.NGINX_IMAGE}", False),
            ({"MOCK_FAIL": "run"}, "could not start the bundle server", False),
            ({"MOCK_NOPORT": "1"}, "docker did not report the bundle server's port", True),
            ({"MOCK_FAIL": "exec"}, "could not copy the bundle into the server", True),
        ],
    )
    def test_a_server_that_cannot_be_made_ends_the_install(
        self,
        rig: Rig,
        capsys: pytest.CaptureFixture[str],
        variables: dict[str, str],
        message: str,
        server_stopped: bool,
    ) -> None:
        """The message is printed, the exit is 1, nothing is installed, and a server that was started is stopped.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
            variables: what the mocks do.
            message: what the tool prints.
            server_stopped: whether a container was started, so must be stopped.
        """
        rig.mock(**variables)

        status = rig.install()

        assert status == 1
        assert capsys.readouterr().out.splitlines()[-1] == message
        assert not any("rauc install" in line for line in rig.calls())
        assert ("docker stop cid" in rig.calls()) is server_stopped

    def test_a_server_that_never_answers_ends_the_install(self, rig: Rig, capsys: pytest.CaptureFixture[str]) -> None:
        """After 30 seconds of failed reads of the bundle the install stops and the server is stopped.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        rig.mock(MOCK_CURL_RC="1")
        rig.clock(20)

        status = rig.install()

        assert status == 1
        assert capsys.readouterr().out.splitlines()[-1] == "the bundle server did not answer within 30s"
        assert "docker stop cid" in rig.calls()

    def test_a_failed_read_ends_the_install_with_its_status_and_no_message(
        self, rig: Rig, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The board's command fails: its status is the exit status, and no server was started.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        rig.mock(MOCK_FAIL_ON="date +%s")

        status = rig.install()

        assert status == 7
        assert capsys.readouterr().out.splitlines() == ["== before", *BEFORE.splitlines()]
        assert not any(line.startswith("docker") for line in rig.calls())

    def test_the_gate_failing_ends_the_install_before_the_board_is_reached(self, rig: Rig) -> None:
        """A tree the gate refuses is never installed.

        Args:
            rig: the mocks.
        """
        rig.mock(MOCK_GATE_RC="3")

        status = rig.install()

        assert status == 1
        assert rig.calls() == []

    def test_a_missing_tool_ends_the_install_with_its_message(
        self, rig: Rig, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A command that cannot be started is named on standard error, and the exit is 1.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        (rig.root / "co" / "tools" / "reproducibility_gate.py").unlink()

        status = rig.install()

        assert status == 1
        assert capsys.readouterr().err.startswith("kiosk-install: ")

    def test_an_install_that_leaves_the_slots_as_they_were_is_refused(
        self, rig: Rig, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The target slot is not next to boot: the exit is 1, and no reboot is suggested.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        rig.mock(MOCK_STALE="1")

        status = rig.install()

        shown = capsys.readouterr().out
        assert status == 1
        assert shown.splitlines()[-1] == "REFUSING: install did not activate the target slot"
        assert "Now:" not in shown

    def test_a_rauc_failure_exits_with_its_status_and_reads_no_pstore(self, rig: Rig) -> None:
        """Only the ssh's own failure, 255, waits for the board; another status goes straight out.

        Args:
            rig: the mocks.
        """
        rig.mock(MOCK_RAUC_RC="1")

        status = rig.install()

        assert status == 1
        assert (rig.root / "state" / "boot_calls").read_text().strip() == "1"
        assert not any("for f in /sys/fs/pstore" in line for line in rig.calls())
        assert len(rig.streams()) == 3


class TestSessionLost:
    """An ssh that fails outright, 255, is followed by a wait for the board and a read of its pstore."""

    def test_a_board_that_reset_has_its_pstore_printed(self, rig: Rig, capsys: pytest.CaptureFixture[str]) -> None:
        """A new boot id means a reset: the pstore follows, stamped.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        rig.mock(MOCK_RAUC_RC="255", MOCK_BOOT_AFTER="new")

        status = rig.install()

        captured = capsys.readouterr()
        assert status == 255
        assert "== board reset during install (boot_id bootid -> bootid2); its pstore follows" in captured.err
        assert "[pstore] == /sys/fs/pstore/dmesg-ramoops-0" in captured.out

    def test_a_board_that_did_not_reset_is_said_to_be_installing(
        self, rig: Rig, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The same boot id means the install may still be running; no pstore is read.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        rig.mock(MOCK_RAUC_RC="255", MOCK_BOOT_AFTER="same")

        status = rig.install()

        assert status == 255
        assert "session lost with no reset (boot_id unchanged)" in capsys.readouterr().err
        assert not any("for f in /sys/fs/pstore" in line for line in rig.calls())

    def test_a_board_that_does_not_answer_is_given_up_on_after_300_seconds(
        self, rig: Rig, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """No answer within 300 seconds: the pstore is not read and the exit is still 255.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        rig.mock(MOCK_RAUC_RC="255", MOCK_BOOT_AFTER="down")
        rig.clock(200)

        status = rig.install()

        assert status == 255
        assert "board did not answer within 300s -- pstore not read" in capsys.readouterr().err


class TestUsage:
    """The arguments the tool takes."""

    @pytest.mark.parametrize("flag", ["-h", "--help"])
    def test_help_prints_the_header_and_exits_0(self, rig: Rig, capsys: pytest.CaptureFixture[str], flag: str) -> None:
        """The usage is the module's header, on standard output.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
            flag: the help flag.
        """
        status = rig.install(flag)

        assert status == 0
        assert "tools/kiosk-install.py <place> <bundle>" in capsys.readouterr().out
        assert rig.calls() == []

    @pytest.mark.parametrize("argv", [[], ["place"], ["", "bundle"], ["place", ""]])
    def test_a_missing_place_or_bundle_prints_the_usage_and_exits_2(
        self, rig: Rig, capsys: pytest.CaptureFixture[str], argv: list[str]
    ) -> None:
        """The usage goes to standard error.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
            argv: the arguments.
        """
        status = kiosk_install.main(argv)

        captured = capsys.readouterr()
        assert status == 2
        assert captured.out == ""
        assert "tools/kiosk-install.py <place> <bundle>" in captured.err
        assert rig.calls() == []

    def test_a_bundle_that_is_not_a_file_is_refused(self, rig: Rig, capsys: pytest.CaptureFixture[str]) -> None:
        """The exit is 1 and the message names the path as given.

        Args:
            rig: the mocks.
            capsys: what the tool printed.
        """
        status = rig.install(PLACE, "missing.raucb")

        assert status == 1
        assert capsys.readouterr().out == "no bundle at missing.raucb\n"
        assert rig.calls() == []

    def test_run_as_a_program_it_takes_the_command_line(self, rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
        """The program's entry point passes its arguments and exits with the status.

        Args:
            rig: the mocks.
            monkeypatch: sets the command line.
        """
        monkeypatch.setattr(sys, "argv", ["kiosk-install.py", "--help"])

        with pytest.raises(SystemExit) as raised:
            runpy.run_path(str(TOOL), run_name="__main__")

        assert raised.value.code == 0
        assert rig.calls() == []


class TestHelpers:
    """The pieces an install is made of."""

    @pytest.mark.parametrize(
        ("before", "after", "expected"),
        [
            (BEFORE, "BOOT_ORDER=B A\nBOOT_A_LEFT=0\nBOOT_B_LEFT=3", True),
            ("Booted from: rootfs.1 (B)", "BOOT_ORDER=A B\nBOOT_A_LEFT=3\nBOOT_B_LEFT=0", True),
            ("nothing booted", "BOOT_ORDER=B A\nBOOT_B_LEFT=3", False),
            ("Booted from: rootfs.0 (C)", "BOOT_ORDER=B A\nBOOT_B_LEFT=3", False),
            (BEFORE + "\n" + BEFORE, "BOOT_ORDER=B A\nBOOT_B_LEFT=3", False),
            (BEFORE, "BOOT_ORDER=A B\nBOOT_B_LEFT=3", False),
            (BEFORE, "BOOT_ORDER=B A\nBOOT_B_LEFT=0", False),
            (BEFORE, "BOOT_ORDER=B A", False),
            (BEFORE, "BOOT_ORDER=B A\nBOOT_B_LEFT=three", False),
            (BEFORE, "", False),
        ],
    )
    def test_target_activated(self, before: str, after: str, expected: bool) -> None:
        """The slot not booted before leads BOOT_ORDER and has a counter above 0, or the answer is no.

        Args:
            before: the slot state before.
            after: the slot state after.
            expected: whether the target slot is activated.
        """
        assert kiosk_install.target_activated(before, after) is expected

    def test_line_ts_is_the_hosts_time_to_the_microsecond_with_its_offset(self) -> None:
        """The prefix is an ISO local time, six fraction digits and a numeric offset, then the message."""
        assert kiosk_install.line_ts("msg").endswith(" msg")
        stamp = kiosk_install.line_ts("msg").split(" ")[0]
        assert len(stamp) == len("2026-01-02T03:04:05.123456+0000")
        assert stamp[10] == "T"
        assert stamp[19] == "."
        assert stamp[-5] in "+-"

    def test_stamp_tags_each_line_and_notes_the_end_on_standard_error(self, capsys: pytest.CaptureFixture[str]) -> None:
        """A last line without a newline is stamped as well.

        Args:
            capsys: what was printed.
        """
        kiosk_install.stamp("tag", ["one\n", "two"])

        captured = capsys.readouterr()
        assert [line.split(" ", 1)[1] for line in captured.out.splitlines()] == ["[tag] one", "[tag] two"]
        assert captured.err.split(" ", 1)[1] == "[tag] session ended\n"

    def test_stamp_output_keeps_a_carriage_return_and_replaces_a_byte_that_is_not_text(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A line ends at a newline only, and the output is decoded without failing.

        Args:
            capsys: what was printed.
        """
        proc = subprocess.Popen(["sh", "-c", r"printf 'a\rb\nc\377'"], stdout=subprocess.PIPE)

        kiosk_install.stamp_output("tag", proc)
        proc.wait()

        lines = [line.split(" ", 1)[1] for line in capsys.readouterr().out.split("\n")[:-1]]
        assert lines == ["[tag] a\rb", "[tag] c\ufffd"]

    @pytest.mark.parametrize(("returncode", "expected"), [(0, 0), (255, 255), (-15, 143)])
    def test_exit_status_is_the_shells(self, returncode: int, expected: int) -> None:
        """A signal's end reads as 128 plus the signal.

        Args:
            returncode: the child's return code.
            expected: the exit status.
        """
        assert kiosk_install.exit_status(returncode) == expected

    def test_sigterm_ends_the_process_through_the_normal_exit(self, rig: Rig) -> None:
        """The handler `main` sets raises `SystemExit`, so the cleanup runs.

        Args:
            rig: the mocks.
        """
        rig.install()

        assert signal.getsignal(signal.SIGTERM) is kiosk_install.terminate
        with pytest.raises(SystemExit) as raised:
            kiosk_install.terminate(signal.SIGTERM, None)
        assert raised.value.code == 143
