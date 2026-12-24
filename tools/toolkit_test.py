"""The refusals, command runs and fingerprints the tools share."""

import sys
from pathlib import Path

import pytest
import toolkit
from command_mocks import ToolMocks


def test_a_refusal_prints_its_lines_on_standard_error_and_returns_its_status(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A refusal that is not told otherwise reports on standard error.

    Args:
        capsys: Captures the output.
    """
    status = toolkit.RefusalError(["one", "two"], 3).emit()

    captured = capsys.readouterr()
    assert (status, captured.err, captured.out) == (3, "one\ntwo\n", "")


def test_a_refusal_can_print_on_standard_output(capsys: pytest.CaptureFixture[str]) -> None:
    """The lines of a refusal marked for standard output go there.

    Args:
        capsys: Captures the output.
    """
    status = toolkit.RefusalError(["one"], to_stdout=True).emit()

    captured = capsys.readouterr()
    assert (status, captured.out, captured.err) == (1, "one\n", "")


def test_a_command_is_run_with_its_input_and_its_output_captured() -> None:
    """The output and status of a real command come back."""
    done = toolkit.run_tool([sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read().upper())"], b"abc")

    assert (done.returncode, done.stdout) == (0, b"ABC")


def test_a_missing_command_reads_as_status_127() -> None:
    """A tool that is not installed fails the way a shell reports it, and does not raise."""
    done = toolkit.run_tool(["no-such-tool-for-this-test"])

    assert done.returncode == 127
    assert b"no-such-tool-for-this-test: command not found" in done.stderr


def test_undecodable_output_is_replaced() -> None:
    """Output that is not UTF-8 still reads as text."""
    assert toolkit.text(b"a\xffb") == "a�b"


def test_a_fingerprint_is_what_follows_the_equals_sign(tool_mocks: ToolMocks) -> None:
    """The line openssl prints is reduced to its fingerprint, and a certificate that is not read gives none.

    Args:
        tool_mocks: Mocks openssl.
    """
    assert toolkit.fingerprint(b"CERT-one\n") == "CERT-one"
    assert toolkit.fingerprint(b"junk\n") == ""
    assert tool_mocks.calls[0][:5] == ["openssl", "x509", "-noout", "-fingerprint", "-sha256"]


def test_a_fingerprint_run_reports_what_openssl_complained_of(tmp_path: Path, tool_mocks: ToolMocks) -> None:
    """The error stream comes back with the fingerprint, and a file is read through `-in`.

    Args:
        tmp_path: Holds the certificates.
        tool_mocks: Mocks openssl.
    """
    good, bad = tmp_path / "good.pem", tmp_path / "bad.pem"
    good.write_text("CERT-file\n")
    bad.write_text("nothing\n")

    assert toolkit.fingerprint_run(["-in", str(good)]) == ("CERT-file", "")
    assert toolkit.fingerprint_run(["-in", str(bad)])[0] == ""
    assert toolkit.fingerprint_run(["-in", str(bad)])[1].startswith("unable to load certificate")
    assert tool_mocks.calls[0][-2:] == ["-in", str(good)]


def test_the_baked_keyring_is_read_with_debugfs(tmp_path: Path, tool_mocks: ToolMocks) -> None:
    """The rootfs is given to debugfs with the command that prints the keyring.

    Args:
        tmp_path: Holds the rootfs.
        tool_mocks: Mocks debugfs.
    """
    rootfs = tmp_path / "rootfs.ext4"
    rootfs.write_text("CERT-baked\n")

    assert toolkit.baked_keyring(rootfs).stdout == b"CERT-baked\n"
    assert tool_mocks.calls == [["debugfs", "-R", "cat /etc/rauc/keyring.pem", str(rootfs)]]
