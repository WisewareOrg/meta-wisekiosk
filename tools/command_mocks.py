"""Mocks of the commands the tools run, so no test touches a key, a card or a board."""

import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import toolkit

Answer = Callable[[list[str], bytes], subprocess.CompletedProcess[bytes]]
real_run_tool = toolkit.run_tool


def finished(argv: Sequence[object], code: int = 0, out: str = "", err: str = "") -> subprocess.CompletedProcess[bytes]:
    """Make a finished command.

    Args:
        argv: The command the mock stands in for.
        code: Its exit status.
        out: Its standard output.
        err: Its error stream.

    Returns:
        The finished command.
    """
    return subprocess.CompletedProcess([str(word) for word in argv], code, out.encode(), err.encode())


def mock_openssl(argv: list[str], stdin: bytes) -> subprocess.CompletedProcess[bytes]:
    """Stand in for openssl: a certificate is any text with a `CERT-` line, and its fingerprint is that line.

    `req` writes a key and a certificate to the files it is told.

    Args:
        argv: The openssl command line.
        stdin: What openssl reads from standard input.

    Returns:
        The finished command.
    """
    if argv[1] == "req":
        Path(argv[argv.index("-keyout") + 1]).write_text("KEY\n")
        Path(argv[argv.index("-out") + 1]).write_text("CERT-generated\n")
        return finished(argv)
    pem = Path(argv[argv.index("-in") + 1]).read_bytes() if "-in" in argv else stdin
    names = [line for line in pem.decode().splitlines() if line.startswith("CERT-")]
    if not names:
        return finished(argv, 1, err="unable to load certificate\nsecond\nthird\nfourth\n")
    return finished(argv, out=f"sha256 Fingerprint={names[0]}\n")


def mock_debugfs(argv: list[str], _stdin: bytes) -> subprocess.CompletedProcess[bytes]:
    """Stand in for debugfs: the rootfs file's text is the keyring, and a file with no certificate is no ext4.

    Args:
        argv: The debugfs command line.
        _stdin: What debugfs reads from standard input, unused.

    Returns:
        The finished command.
    """
    content = Path(argv[-1]).read_text() if Path(argv[-1]).is_file() else ""
    if "CERT-" not in content:
        return finished(argv, 1, err="debugfs: Bad magic number\nsecond\nthird\nfourth\n")
    return finished(argv, out=content)


class ToolMocks:
    """The commands run through `toolkit.run_tool`, mocked by name; any other command runs for real.

    Attributes:
        calls: Each command run, as its words.
        answers: The mock for each command name.
    """

    calls: list[list[str]]
    answers: dict[str, Answer]

    def __init__(self) -> None:
        """Mock openssl and debugfs."""
        self.calls: list[list[str]] = []
        self.answers: dict[str, Answer] = {"openssl": mock_openssl, "debugfs": mock_debugfs}

    def __call__(self, args: Sequence[str | Path], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        """Run one command.

        Args:
            args: The command and its arguments.
            stdin: What the command reads.

        Returns:
            The mock's answer, or the real command's.
        """
        argv = [str(word) for word in args]
        self.calls.append(argv)
        answer = self.answers.get(argv[0])
        return answer(argv, stdin) if answer else real_run_tool(args, stdin)


class SubprocessMocks:
    """The commands run through `subprocess.run`, mocked by name; a command with no mock fails the test.

    Attributes:
        calls: Each command run, as its words.
        answers: The mock for each command name, given the words and the keyword arguments.
    """

    calls: list[list[str]]
    answers: dict[str, Callable[[list[str], dict[str, object]], subprocess.CompletedProcess[Any]]]

    def __init__(self) -> None:
        """Start with no mock."""
        self.calls: list[list[str]] = []
        self.answers: dict[str, Callable[[list[str], dict[str, object]], subprocess.CompletedProcess[Any]]] = {}

    def __call__(self, args: Sequence[str | Path], **kwargs: object) -> subprocess.CompletedProcess[Any]:
        """Run one command.

        Args:
            args: The command and its arguments.
            **kwargs: The `subprocess.run` keyword arguments.

        Returns:
            The mock's answer.
        """
        argv = [str(word) for word in args]
        self.calls.append(argv)
        assert argv[0] in self.answers, f"no mock for {argv}"
        return self.answers[argv[0]](argv, kwargs)


class PopenMock:
    """A started command that runs nothing: it ends with a stated status, and records what was done to it.

    Attributes:
        argv: The command's words.
        returncode: The exit status it ends with.
        running: Whether it has not ended.
        terminated: Whether it was asked to stop.
        wait_error: An error the first wait raises, as a signal arriving during it would.
    """

    argv: list[str]
    returncode: int
    running: bool
    terminated: bool
    wait_error: BaseException | None

    def __init__(self, argv: Sequence[str | Path], returncode: int = 0) -> None:
        """Start it.

        Args:
            argv: The command's words.
            returncode: The exit status it ends with.
        """
        self.argv = [str(word) for word in argv]
        self.returncode = returncode
        self.running = True
        self.terminated = False
        self.wait_error: BaseException | None = None

    def __enter__(self) -> "PopenMock":
        """Enter the command's context.

        Returns:
            The command.
        """
        return self

    def __exit__(self, *_exc: object) -> None:
        """Leave the command's context, which waits for it.

        Args:
            *_exc: The exception raised in the context, unused.
        """
        self.running = False

    def wait(self) -> int:
        """Wait for it to end.

        Returns:
            Its exit status.

        Raises:
            BaseException: The error set to arrive during the first wait.
        """
        if self.wait_error:
            error, self.wait_error = self.wait_error, None
            raise error
        self.running = False
        return self.returncode

    def poll(self) -> int | None:
        """Say whether it has ended.

        Returns:
            Its exit status, or None while it runs.
        """
        return None if self.running else self.returncode

    def terminate(self) -> None:
        """Ask it to stop."""
        self.terminated = True
