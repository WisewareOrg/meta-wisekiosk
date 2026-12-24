"""What the tools that touch signing keys, cards and boards share: refusals, running a command, fingerprints."""

import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

DEBUGFS_KEYRING = "cat /etc/rauc/keyring.pem"


class RefusalError(Exception):
    """A step that stops the tool: the lines it prints, and the exit status it ends with.

    Attributes:
        lines: What the tool prints before it stops.
        code: The exit status.
        to_stdout: Whether the lines go to standard output and not to standard error.
    """

    lines: list[str]
    code: int
    to_stdout: bool

    def __init__(self, lines: Sequence[str] = (), code: int = 1, *, to_stdout: bool = False) -> None:
        """Hold what the refusal prints and its exit status.

        Args:
            lines: What the tool prints before it stops.
            code: The exit status.
            to_stdout: Whether the lines go to standard output and not to standard error.
        """
        super().__init__("\n".join(lines))
        self.lines = list(lines)
        self.code = code
        self.to_stdout = to_stdout

    def emit(self) -> int:
        """Print the lines.

        Returns:
            The exit status.
        """
        stream = sys.stdout if self.to_stdout else sys.stderr
        for line in self.lines:
            print(line, file=stream)
        return self.code


def run_tool(args: Sequence[str | Path], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    """Run a command and capture its output, a missing command reading as status 127.

    Args:
        args: The command and its arguments.
        stdin: What the command reads.

    Returns:
        The finished command.
    """
    try:
        return subprocess.run(args, input=stdin, capture_output=True, check=False)
    except FileNotFoundError:
        return subprocess.CompletedProcess(args, 127, b"", f"{args[0]}: command not found\n".encode())


def text(data: bytes) -> str:
    """Decode a command's output.

    Args:
        data: The output.

    Returns:
        The text, undecodable bytes replaced.
    """
    return data.decode(errors="replace")


def fingerprint_run(extra: Sequence[str], pem: bytes = b"") -> tuple[str, str]:
    """Read the SHA-256 fingerprint of the certificate openssl is given.

    Args:
        extra: The arguments after `openssl x509`'s fixed ones, such as `-in <file>`.
        pem: What openssl reads from standard input.

    Returns:
        The fingerprint, empty when openssl read no certificate, and openssl's complaint.
    """
    done = run_tool(["openssl", "x509", "-noout", "-fingerprint", "-sha256", *extra], pem)
    lines = [line.rpartition("=")[2] for line in text(done.stdout).splitlines()]
    return "\n".join(lines), text(done.stderr)


def fingerprint(pem: bytes) -> str:
    """Read the SHA-256 fingerprint of a certificate in PEM form.

    Args:
        pem: The certificate.

    Returns:
        The fingerprint, empty when no certificate could be read.
    """
    return fingerprint_run([], pem)[0]


def baked_keyring(rootfs: Path | str) -> subprocess.CompletedProcess[bytes]:
    """Read the keyring baked into a rootfs image with debugfs.

    Args:
        rootfs: The rootfs.ext4 image.

    Returns:
        The finished debugfs, its output the keyring when it could be read.
    """
    return run_tool(["debugfs", "-R", DEBUGFS_KEYRING, rootfs])
