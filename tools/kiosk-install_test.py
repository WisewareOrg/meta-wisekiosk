"""Unit test for kiosk-install.py: an install to a board, end to end against a mock board.

The mock board is a `kiosk-ssh.sh` beside the tool, called as `kiosk-ssh.sh <board> <command>`: it answers the
reads and leaves the streaming commands sleeping. `nginx` and `curl` are mocks too: the nginx mock records the port
and the files its configuration serves, writes its pid file as nginx does once it holds the port, and stays up until it
is stopped; the curl mock always gets an answer. Each mock records its calls in a log the cases read. A `flock`, an
`ssh` and a `getent` on `PATH` record their calls, since an install takes no host lock and resolves no address; keeping a second install
off the board is the caller's, as docs/updates.md says.
"""

import importlib.util
import os
import re
import signal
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
case "$cmd" in
    *'dmesg -w'*|*'journalctl -f'*|*'while true'*)
        echo $$ >> "$MOCK_STATE/streams"
        exec sleep 600 ;;
    *fw_printenv*)
        if [ -e "$MOCK_STATE/installed" ]; then
            printf 'BOOT_ORDER=B A\\nBOOT_A_LEFT=0\\nBOOT_B_LEFT=3\\nBooted from: rootfs.0 (A)\\n'
        else
            printf 'BOOT_ORDER=A B\\nBOOT_A_LEFT=3\\nBOOT_B_LEFT=3\\nBooted from: rootfs.0 (A)\\n'
        fi ;;
    *'date +%s'*) date +%s ;;
    *SSH_CLIENT*) echo local ;;
    *boot_id*) echo bootid ;;
    *'rauc install'*)
        i=0
        while [ "$(wc -l < "$MOCK_STATE/streams" 2>/dev/null || echo 0)" -lt 3 ] && [ "$i" -lt 200 ]; do
            sleep 0.05
            i=$((i + 1))
        done
        touch "$MOCK_STATE/installed" ;;
    *) echo ok ;;
esac
"""

NGINX_MOCK = """#!/bin/sh
root=$(sed -n 's/.*root \\([^;]*\\);.*/\\1/p' "$2")
echo "nginx port=$(sed -n 's/.*listen \\([0-9]*\\);.*/\\1/p' "$2") served=$(ls "$root")" >> "$MOCK_LOG"
echo $$ >> "$MOCK_STATE/nginx"
[ -z "$MOCK_PORT_TAKEN" ] || exit 1
echo $$ > "$(sed -n 's/^pid \\([^;]*\\);/\\1/p' "$2")"
exec sleep 600
"""

SUCCESS_MOCK = """#!/bin/sh
exit 0
"""

BANNED_MOCK = """#!/bin/sh
echo "$(basename "$0") $*" >> "$MOCK_BANNED"
exit 255
"""


class Rig:
    """A scratch checkout holding the tool's mocks, and the way to run the tool against them.

    Attributes:
        log: what the mocks recorded of their calls.
        banned: what the mocks of the calls an install must not make recorded.
        bundle: a bundle on this host.
        state: where the mock board keeps its state.
    """

    log: Path
    banned: Path
    bundle: Path
    state: Path

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Write the mocks and point the tool at them.

        Args:
            root: the scratch directory.
            monkeypatch: sets the environment and the tool's directory.
        """
        self.log = root / "log"
        self.banned = root / "banned"
        self.bundle = root / "bundle.raucb"
        self.state = root / "state"
        tools = root / "co" / "tools"
        tools.mkdir(parents=True)
        (root / "bin").mkdir()
        self.state.mkdir()
        self.log.touch()
        self.bundle.touch()
        scripts = {
            tools / "kiosk-ssh.sh": BOARD_MOCK,
            root / "bin" / "nginx": NGINX_MOCK,
            root / "bin" / "curl": SUCCESS_MOCK,
        }
        scripts.update({root / "bin" / name: BANNED_MOCK for name in ("ssh", "flock", "getent")})
        for path, text in scripts.items():
            path.write_text(text)
            path.chmod(0o755)
        monkeypatch.setenv("PATH", f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("MOCK_LOG", str(self.log))
        monkeypatch.setenv("MOCK_BANNED", str(self.banned))
        monkeypatch.setenv("MOCK_STATE", str(self.state))
        monkeypatch.setenv("MOCK_PORT_TAKEN", "")
        monkeypatch.delenv("KIOSK_SERVE_PORT", raising=False)
        monkeypatch.setattr(kiosk_install, "TOOLS", tools)
        monkeypatch.setattr(kiosk_install, "sleep", lambda _seconds: None)
        monkeypatch.chdir(root)

    def install(self) -> int:
        """Run the tool for the board and the bundle.

        Returns:
            Its exit status.
        """
        return kiosk_install.main([PLACE, str(self.bundle)])

    def calls(self) -> list[str]:
        """Read the mocks' log.

        Returns:
            Its lines.
        """
        return self.log.read_text().splitlines()

    def pids(self, name: str) -> list[int]:
        """Read the pids a mock recorded.

        Args:
            name: `streams` for the mock board's streaming commands, `nginx` for the bundle server.

        Returns:
            The pids.
        """
        path = self.state / name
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
    """An install to a board, up to the slot check."""

    def test_the_call_ends_normally(self, rig: Rig) -> None:
        """A good install exits 0.

        Args:
            rig: the mocks.
        """
        assert rig.install() == 0

    def test_every_call_to_the_board_names_it(self, rig: Rig) -> None:
        """No command reaches a board but the one it was given.

        Args:
            rig: the mocks.
        """
        rig.install()

        board_calls = [line for line in rig.calls() if line.startswith("kiosk-ssh ")]
        assert board_calls
        assert all(line.startswith(f"kiosk-ssh {PLACE} ") for line in board_calls)

    def test_it_clears_the_boards_pstore_once(self, rig: Rig) -> None:
        """Both records are removed, in one call.

        Args:
            rig: the mocks.
        """
        rig.install()

        cleared = [
            line
            for line in rig.calls()
            if re.search(r"rm -f /sys/fs/pstore/dmesg-ramoops-.* /sys/fs/pstore/ftrace-ramoops-0", line)
        ]
        assert len(cleared) == 1

    def test_it_arms_no_recorder(self, rig: Rig) -> None:
        """No command writes to a kernel tracer's switch.

        Args:
            rig: the mocks.
        """
        rig.install()

        assert not any(
            word in line for line in rig.calls() for word in ("record_ftrace", "watchdog_thresh", "set_ftrace_filter")
        )

    def test_no_streaming_ssh_is_left_after_it_ends(self, rig: Rig) -> None:
        """Every stream the mock board started is gone once the install ends.

        Args:
            rig: the mocks.
        """
        rig.install()

        assert rig.pids("streams")
        for pid in rig.pids("streams"):
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)

    @pytest.mark.parametrize(("chosen", "port"), [(None, "8099"), ("9123", "9123")])
    def test_the_board_installs_the_bundle_nginx_serves_alone(
        self, rig: Rig, monkeypatch: pytest.MonkeyPatch, chosen: str | None, port: str
    ) -> None:
        """The board fetches from the port nginx serves on, at the address its ssh session comes from.

        Args:
            rig: the mocks.
            monkeypatch: sets the port.
            chosen: `KIOSK_SERVE_PORT`, or None to leave it unset.
            port: the port expected.
        """
        if chosen:
            monkeypatch.setenv("KIOSK_SERVE_PORT", chosen)

        rig.install()

        assert f"nginx port={port} served=bundle.raucb" in rig.calls()
        assert f"kiosk-ssh {PLACE} rauc install http://local:{port}/bundle.raucb" in rig.calls()

    def test_no_nginx_is_left_after_it_ends(self, rig: Rig) -> None:
        """The bundle server is gone once the install ends.

        Args:
            rig: the mocks.
        """
        rig.install()

        (pid,) = rig.pids("nginx")
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)

    def test_nothing_is_installed_when_another_server_holds_the_port(
        self, rig: Rig, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An answer on the port from a server the install did not start is not taken for its own.

        Args:
            rig: the mocks.
            monkeypatch: makes nginx end without the port, while the curl mock still gets an answer.
        """
        monkeypatch.setenv("MOCK_PORT_TAKEN", "1")

        assert rig.install() == 1
        assert not any("rauc install" in line for line in rig.calls())

    def test_it_takes_no_host_lock(self, rig: Rig) -> None:
        """No `flock` is called.

        Args:
            rig: the mocks.
        """
        rig.install()

        assert not rig.banned.exists() or "flock " not in rig.banned.read_text()

    def test_it_resolves_no_address(self, rig: Rig) -> None:
        """No `ssh` or `getent` is called.

        Args:
            rig: the mocks.
        """
        rig.install()

        assert not rig.banned.exists() or not re.search(r"^(ssh|getent) ", rig.banned.read_text(), re.MULTILINE)
