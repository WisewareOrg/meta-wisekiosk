"""What the tools touching signing keys, cards and boards share: refusals, signal exits, commands, fingerprints."""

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
    """

    lines: list[str]
    code: int

    def __init__(self, lines: Sequence[str] = (), code: int = 1) -> None:
        """Hold what the refusal prints and its exit status.

        Args:
            lines: What the tool prints before it stops.
            code: The exit status.
        """
        super().__init__("\n".join(lines))
        self.lines = list(lines)
        self.code = code

    def emit(self) -> int:
        """Print the lines to standard error.

        Returns:
            The exit status.
        """
        for line in self.lines:
            print(line, file=sys.stderr)
        return self.code


def terminate(signum: int, _frame: object) -> None:
    """Turn a termination signal into an exit, so the work in progress is stopped and cleaned up.

    Args:
        signum: The signal.
        _frame: The interrupted frame, unused.

    Raises:
        SystemExit: Always, with the conventional status for the signal.
    """
    raise SystemExit(128 + signum)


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
