"""The replay proxy: a mitmdump on the test host that answers from one recording and kills every other request."""

import json
import shutil
import socket
import subprocess
from pathlib import Path
from typing import NamedTuple

from tenacity import Retrying, stop_after_delay, wait_fixed

_LISTEN_TIMEOUT_SECONDS = 60
_LISTEN_INTERVAL_SECONDS = 0.1
_STOP_TIMEOUT_SECONDS = 5


class Flow(NamedTuple):
    """One flow of a recording or of a proxy's run, as `flows.py` prints it.

    Attributes:
        method: the HTTP method; None for a flow that is not HTTP.
        url: the URL requested; `tcp://<host>:<port>` for a flow that is not HTTP.
        is_replay: "response" where the proxy answered from the recording.
    """

    method: str | None
    url: str
    is_replay: str | None


class Proxy:
    """One mitmdump that replays one recording, on a free loopback port.

    `start` comes before every other method. `served` and `killed` read the flows mitmdump saves, and work while it
    runs and after `stop`.
    """

    def __init__(self, har: str, directory: Path) -> None:
        """Bind to a recording and to the directory the proxy writes in.

        Args:
            har: the recording.
            directory: where mitmdump's output goes, as `proxy.log`, and its flows, as `proxy.flows`.
        """
        self.har = har
        self.log = directory / "proxy.log"
        self._saved_flows = directory / "proxy.flows"
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port: int = free.getsockname()[1]

    def start(self) -> None:
        """Start mitmdump and wait until it listens; one that never does is stopped.

        Raises:
            OSError: mitmdump is not on `PATH`, ended before it listened, or did not listen in time.
        """
        options = (
            "server_replay_extra=kill",
            "server_replay_reuse=true",
            "connection_strategy=lazy",
            "upstream_cert=false",
        )
        command = [_mitmdump(), "--listen-host", "127.0.0.1", "--listen-port", str(self.port)]
        command += ["--server-replay", self.har, "--save-stream-file", str(self._saved_flows)]
        command += [argument for option in options for argument in ("--set", option)]
        with self.log.open("w") as log:
            self._process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            self._wait_until_listening()
        except OSError:
            self.stop()
            raise

    def stop(self) -> None:
        """Stop mitmdump."""
        self._process.terminate()
        try:
            self._process.wait(timeout=_STOP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()

    def served(self) -> dict[tuple[str | None, str], int]:
        """Count how often each request of the recording was answered from it.

        Returns:
            The count for each method and URL in the recording; 0 for one that was never answered.
        """
        counts = {(flow.method, flow.url): 0 for flow in _flows(self.har)}
        for flow in _flows(self._saved_flows, growing=True):
            if flow.is_replay == "response" and (flow.method, flow.url) in counts:
                counts[flow.method, flow.url] += 1
        return counts

    def killed(self) -> list[str]:
        """List what was requested and not answered from the recording.

        Returns:
            The URL of each such flow, in the order mitmdump saved them.
        """
        return [flow.url for flow in _flows(self._saved_flows, growing=True) if flow.is_replay != "response"]

    def _wait_until_listening(self) -> None:
        """Connect to the port until it accepts.

        Raises:
            OSError: mitmdump ended, or did not listen in time.
        """
        for attempt in Retrying(
            stop=stop_after_delay(_LISTEN_TIMEOUT_SECONDS), wait=wait_fixed(_LISTEN_INTERVAL_SECONDS), reraise=True
        ):
            if self._process.poll() is not None:
                raise OSError(f"mitmdump exited {self._process.returncode}")
            with attempt, socket.create_connection(("127.0.0.1", self.port), timeout=_LISTEN_INTERVAL_SECONDS):
                pass


def _mitmdump() -> str:
    """Find mitmdump, which `mise.toml` pins.

    Returns:
        Its path.

    Raises:
        OSError: it is not on `PATH`.
    """
    found = shutil.which("mitmdump")
    if found is None:
        raise OSError("mitmdump is not on PATH: run under `mise exec`")
    return found


def _flows(path: str | Path, *, growing: bool = False) -> list[Flow]:
    """Read the flows of a file with `flows.py`, in the Python beside mitmdump, which has mitmproxy.

    The mitmdump on `PATH` must not be one of mise's shims: a shim resolves to the mise binary, which has no such
    Python beside it.

    Args:
        path: a recording, or the flows mitmdump saved.
        growing: mitmdump may still be writing the file, so its last flow may be incomplete and is left out.

    Returns:
        The flows, in the file's order.
    """
    python = Path(_mitmdump()).resolve().parent / "python"
    command = [python, "-I", Path(__file__).with_name("flows.py"), *(["--growing"] if growing else []), path]
    lines = subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout.splitlines()
    return [Flow(**json.loads(line)) for line in lines]
