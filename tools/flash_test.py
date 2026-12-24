"""The flash tool refuses every card, image and keyring it should, and writes and verifies only after it is told to.

The commands it runs (openssl, debugfs, the gate, sudo, blockdev, udevadm) are mocks, and the card is a file;
nothing is written to a device.
"""

import bz2
import os
import pty
import runpy
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import flash
import pytest
from command_mocks import SubprocessMocks, ToolMocks, finished

STAMP = "20260101000000"
FLEET = "CERT-fleet\n"
IMAGE_BYTES = b"wic" * 5000


class Scene:
    """A removable card, a built image, a rootfs baking the fleet cert, and the fleet cert.

    Attributes:
        device: The card's path.
        image: The compressed image.
        rootfs: The rootfs image.
        cert: The fleet cert.
        sysfs: The scratch sysfs.
    """

    device: Path
    image: Path
    rootfs: Path
    cert: Path
    sysfs: Path

    def __init__(self, base: Path) -> None:
        """Lay the files out.

        Args:
            base: The scratch directory.
        """
        self.device = base / "sdz"
        self.device.write_bytes(b"")
        self.sysfs = base / "sys"
        (self.sysfs / "sdz").mkdir(parents=True)
        (self.sysfs / "sdz" / "removable").write_text("1\n")
        self.image = base / f"image-rootfs-{STAMP}.wic.bz2"
        self.image.write_bytes(bz2.compress(IMAGE_BYTES))
        self.rootfs = base / f"image-rootfs-{STAMP}.ext4"
        self.rootfs.write_text(FLEET)
        self.cert = base / "signing.cert.pem"
        self.cert.write_text(FLEET)

    def args(self) -> list[str]:
        """Give the tool's four arguments.

        Returns:
            The device, image, rootfs and cert paths.
        """
        return [str(self.device), str(self.image), str(self.rootfs), str(self.cert)]


@pytest.fixture
def scene(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tool_mocks: ToolMocks) -> Scene:
    """Make the scene, with the card a block device, debugfs on PATH, and the scratch sysfs in place.

    Args:
        tmp_path: The scratch directory.
        monkeypatch: Replaces the block-device test, the sysfs path and the lookup of debugfs.
        tool_mocks: Mocks openssl and debugfs.

    Returns:
        The scene.
    """
    made = Scene(tmp_path)
    real_stat = os.stat

    def stat_of(path: str, *, dir_fd: int | None = None, follow_symlinks: bool = True) -> os.stat_result:
        """Report the card as a block device and anything else as it is.

        Args:
            path: The path.
            dir_fd: Passed on.
            follow_symlinks: Passed on.

        Returns:
            The status.
        """
        found = real_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        if str(path) != str(made.device):
            return found
        return os.stat_result((stat.S_IFBLK | 0o660, *found[1:]))

    monkeypatch.setattr(os, "stat", stat_of)
    monkeypatch.setattr(flash, "SYSFS_BLOCK", made.sysfs)
    monkeypatch.setattr(shutil, "which", lambda name: f"/mock/{name}")
    monkeypatch.delenv("SUDO_ASKPASS", raising=False)
    return made


def answer_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the confirmation answer yes.

    Args:
        monkeypatch: Replaces the confirmation.
    """
    monkeypatch.setattr(flash, "confirm", lambda: True)


def mock_gate(run_mocks: SubprocessMocks, code: int = 0) -> None:
    """Mock the reproducibility gate.

    Args:
        run_mocks: Gives the gate its answer.
        code: The gate's exit status.
    """
    run_mocks.answers[str(flash.HERE / "reproducibility_gate.py")] = lambda argv, _kw: finished(argv, code)


def refused(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the tool and report how it ended.

    Args:
        argv: The tool's arguments.
        capsys: Captures the output.

    Returns:
        The exit status, standard output and error stream.
    """
    code = flash.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


class TestRefusals:
    """Each check fails closed, in the order the tool makes it."""

    def test_the_wrong_number_of_arguments_exits_two_with_the_usage(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Three arguments are a usage error.

        Args:
            capsys: Captures the output.
        """
        code, _out, err = refused(["dev", "a", "b"], capsys)

        assert code == 2
        assert err.startswith("usage: flash.py <device>")

    def test_something_that_is_not_a_block_device_is_refused(
        self, scene: Scene, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A missing path and a regular file both fail the block-device test, reporting on standard output.

        Args:
            scene: The scene.
            capsys: Captures the output.
        """
        regular = scene.image
        missing = scene.device.with_name("nothing")

        for path in (regular, missing):
            code, out, _err = refused([str(path), *scene.args()[1:]], capsys)
            assert (code, out) == (1, f"Error: Device not found or not a block device: {path}\n")

    @pytest.mark.parametrize("removable", ["0\n", "", None])
    def test_a_device_whose_sysfs_removable_is_not_one_is_refused_before_the_image_is_looked_at(
        self, scene: Scene, capsys: pytest.CaptureFixture[str], removable: str | None
    ) -> None:
        """Removable 0, empty, or no sysfs entry all refuse, though the image does not exist.

        Args:
            scene: The scene.
            capsys: Captures the output.
            removable: What sysfs holds, or None for no file.
        """
        flag = scene.sysfs / "sdz" / "removable"
        if removable is None:
            flag.unlink()
        else:
            flag.write_text(removable)
        scene.image.unlink()

        code, _out, err = refused(scene.args(), capsys)

        assert code == 1
        assert f"Error: {scene.device} is not a removable device (sysfs removable is not 1) -- refusing" in err
        assert "Use a USB card reader;" in err

    def test_a_missing_image_names_the_build_recipe(self, scene: Scene, capsys: pytest.CaptureFixture[str]) -> None:
        """The image is looked for before the cert.

        Args:
            scene: The scene.
            capsys: Captures the output.
        """
        scene.image.unlink()
        scene.cert.unlink()

        code, out, _err = refused(scene.args(), capsys)

        assert (code, out) == (1, f"Error: Image not found: {scene.image}\nDid you run 'just build' first?\n")

    @pytest.mark.parametrize(
        ("missing", "message"),
        [("cert", "Error: fleet cert not found: {path}"), ("rootfs", "Error: rootfs not found: {path}")],
    )
    def test_a_missing_cert_or_rootfs_is_refused(
        self, scene: Scene, capsys: pytest.CaptureFixture[str], missing: str, message: str
    ) -> None:
        """Without either there is nothing to verify the card against.

        Args:
            scene: The scene.
            capsys: Captures the output.
            missing: The scene attribute to delete.
            message: What the tool prints.
        """
        path = getattr(scene, missing)
        path.unlink()

        code, _out, err = refused(scene.args(), capsys)

        assert (code, err) == (1, message.format(path=path) + "\n")

    def test_a_missing_debugfs_is_refused(
        self, scene: Scene, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Without debugfs the keyring cannot be verified, so the flash is refused.

        Args:
            scene: The scene.
            monkeypatch: Removes debugfs.
            capsys: Captures the output.
        """
        monkeypatch.setattr(shutil, "which", lambda _name: None)

        code, _out, err = refused(scene.args(), capsys)

        assert (code, err) == (1, "Error: debugfs missing -- cannot verify the keyring; refusing to flash\n")

    @pytest.mark.parametrize(
        ("rootfs_name", "shown"),
        [
            ("image-rootfs-20250101000000.ext4", "  image  build: 20260101000000\n  rootfs build: 20250101000000\n"),
            ("rootfs.ext4", "  image  build: 20260101000000\n  rootfs build: unknown\n"),
        ],
    )
    def test_a_rootfs_from_another_build_is_refused(
        self, scene: Scene, capsys: pytest.CaptureFixture[str], rootfs_name: str, shown: str
    ) -> None:
        """The timestamps must match; a name with none is unknown, never equal to another unknown.

        Args:
            scene: The scene.
            capsys: Captures the output.
            rootfs_name: The rootfs's new name.
            shown: What the tool prints of the two builds.
        """
        renamed = scene.rootfs.with_name(rootfs_name)
        scene.rootfs.rename(renamed)
        scene.rootfs = renamed

        code, _out, err = refused(scene.args(), capsys)

        assert code == 1
        assert err.startswith("Error: cannot tie the rootfs to the image being flashed\n" + shown)
        assert err.endswith("One is stale. Re-run 'just build' so both come from one build.\n")

    def test_an_image_with_no_stamp_is_refused_even_when_the_rootfs_has_none(
        self, scene: Scene, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Two unknown stamps do not match each other.

        Args:
            scene: The scene.
            capsys: Captures the output.
        """
        plain_image, plain_rootfs = scene.image.with_name("plain.bz2"), scene.rootfs.with_name("plain.ext4")
        scene.image.rename(plain_image)
        scene.rootfs.rename(plain_rootfs)

        code, _out, err = refused([str(scene.device), str(plain_image), str(plain_rootfs), str(scene.cert)], capsys)

        assert code == 1
        assert "  image  build: unknown\n  rootfs build: unknown\n" in err

    def test_an_unreadable_fleet_cert_is_refused_with_openssls_first_three_lines(
        self, scene: Scene, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """With no cert there is nothing to verify the card against.

        Args:
            scene: The scene.
            capsys: Captures the output.
        """
        scene.cert.write_text("not a certificate\n")

        code, _out, err = refused(scene.args(), capsys)

        assert code == 1
        assert err.startswith("-- openssl reported: --\nunable to load certificate\nsecond\nthird\nError: cannot read")
        assert f"  {scene.cert}\nUnparseable -- truncated, empty, or not PEM." in err

    def test_a_rootfs_with_no_readable_keyring_is_refused_with_debugfss_first_three_lines(
        self, scene: Scene, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A truncated or foreign rootfs is refused.

        Args:
            scene: The scene.
            capsys: Captures the output.
        """
        scene.rootfs.write_text("no keyring here\n")

        code, _out, err = refused(scene.args(), capsys)

        assert code == 1
        assert err.startswith("-- debugfs reported: --\ndebugfs: Bad magic number\nsecond\nthird\nError: no readable")
        assert f"in:\n  {scene.rootfs}\nTruncated, not an ext4" in err

    def test_a_rootfs_that_bakes_another_keyring_is_refused(
        self, scene: Scene, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A card with the wrong keyring would reject every fleet update.

        Args:
            scene: The scene.
            capsys: Captures the output.
        """
        scene.rootfs.write_text("CERT-other\n")

        code, _out, err = refused(scene.args(), capsys)

        assert code == 1
        assert "Error: the image does not bake the fleet keyring -- refusing to flash.\n" in err
        assert f"  baked   : CERT-other\n  expected: CERT-fleet\n  expected cert: {scene.cert}\n" in err

    def test_a_refused_gate_stops_the_flash_after_the_keyring_is_verified(
        self, scene: Scene, run_mocks: SubprocessMocks, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The gate runs on the rootfs, and its refusal ends the run before the question.

        Args:
            scene: The scene.
            run_mocks: Mocks the gate.
            capsys: Captures the output.
        """
        mock_gate(run_mocks, 1)

        code, out, _err = refused(scene.args(), capsys)

        assert (code, out) == (1, "verified: image bakes the fleet keyring (CERT-fleet)\n")
        assert run_mocks.calls == [[str(flash.HERE / "reproducibility_gate.py"), "--image", str(scene.rootfs)]]

    def test_a_declined_question_aborts(
        self,
        scene: Scene,
        run_mocks: SubprocessMocks,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Nothing is written unless the answer is yes.

        Args:
            scene: The scene.
            run_mocks: Mocks the gate and has no mock of sudo, so a call to it fails the test.
            monkeypatch: Makes the answer no.
            capsys: Captures the output.
        """
        mock_gate(run_mocks)
        monkeypatch.setattr(flash, "confirm", lambda: False)

        code, out, _err = refused(scene.args(), capsys)

        assert code == 1
        assert out.endswith(f"WARNING: This will overwrite all data on {scene.device}!\nAborted.\n")
        assert [call[0] for call in run_mocks.calls] == [str(flash.HERE / "reproducibility_gate.py")]


class TestFlash:
    """After every check and a yes, one privileged call writes and verifies."""

    def test_the_privileged_call_runs_the_writer_under_sudo(
        self,
        scene: Scene,
        run_mocks: SubprocessMocks,
        tool_mocks: ToolMocks,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """One sudo call gets the image and the device; the partition table is then settled.

        Args:
            scene: The scene.
            run_mocks: Mocks the gate and sudo.
            tool_mocks: Mocks udevadm's absence from the real commands.
            monkeypatch: Answers yes.
            capsys: Captures the output.
        """
        mock_gate(run_mocks)
        answer_yes(monkeypatch)
        run_mocks.answers["sudo"] = lambda argv, _kw: finished(argv)
        tool_mocks.answers["udevadm"] = lambda argv, _stdin: finished(argv)

        code, out, _err = refused(scene.args(), capsys)

        sudo = run_mocks.calls[-1]
        assert (code, sudo[:2], sudo[-2:]) == (0, ["sudo", sys.executable], [str(scene.image), str(scene.device)])
        assert sudo[2] == "-c"
        assert out.startswith(f"verified: image bakes the fleet keyring (CERT-fleet)\nFlashing {scene.image} to ")
        assert out.endswith(f"Done. Safe to eject {scene.device}.\n")
        assert ["udevadm", "settle"] in tool_mocks.calls

    def test_an_askpass_program_makes_it_sudo_dash_a(
        self,
        scene: Scene,
        run_mocks: SubprocessMocks,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Sudo consults SUDO_ASKPASS only under -A, and a failed write ends the run with its status.

        Args:
            scene: The scene.
            run_mocks: Mocks the gate and a failing sudo.
            monkeypatch: Answers yes and sets the askpass program.
            capsys: Captures the output.
        """
        mock_gate(run_mocks)
        answer_yes(monkeypatch)
        monkeypatch.setenv("SUDO_ASKPASS", "/mock/askpass")
        run_mocks.answers["sudo"] = lambda argv, _kw: finished(argv, 7)

        code, out, _err = refused(scene.args(), capsys)

        assert (code, run_mocks.calls[-1][:3]) == (7, ["sudo", "-A", sys.executable])
        assert "Done." not in out

    def test_the_privileged_code_runs_and_writes_a_card(self, tmp_path: Path) -> None:
        """The code sudo is given imports the tool and writes the card, as a real interpreter runs it.

        Args:
            tmp_path: Holds the image, the card and the mock blockdev.
        """
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        blockdev = bin_dir / "blockdev"
        blockdev.write_text("#!/bin/sh\nexit 0\n")
        blockdev.chmod(0o755)
        image, card = tmp_path / "x.wic.bz2", tmp_path / "card"
        image.write_bytes(bz2.compress(IMAGE_BYTES))
        card.write_bytes(b"")

        code = subprocess.run(
            [sys.executable, "-c", flash.PRIVILEGED.format(tools=str(flash.HERE)), str(image), str(card)],
            env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"},
            capture_output=True,
            check=False,
        ).returncode

        assert code == 0
        assert card.read_bytes() == IMAGE_BYTES


class TestConfirm:
    """One key answers the question."""

    @pytest.mark.parametrize(("typed", "answer"), [("y", True), ("Y", True), ("n", False), ("", False), ("yes", True)])
    def test_a_piped_answer_is_its_first_character(
        self, monkeypatch: pytest.MonkeyPatch, typed: str, answer: bool, tmp_path: Path
    ) -> None:
        """Only y or Y confirms, and end of input declines.

        Args:
            monkeypatch: Gives the tool its input.
            typed: What is typed.
            answer: Whether it confirms.
            tmp_path: Holds the input file.
        """
        source = tmp_path / "answer"
        source.write_text(typed)
        with source.open() as stream:
            monkeypatch.setattr(sys, "stdin", stream)

            assert flash.confirm() is answer

    @pytest.mark.parametrize(("typed", "answer"), [(b"y", True), (b"x", False)])
    def test_a_terminal_answer_is_read_without_a_newline(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], typed: bytes, answer: bool
    ) -> None:
        """On a terminal the prompt goes to standard error and one key is enough.

        Args:
            monkeypatch: Gives the tool a terminal.
            capsys: Captures the output.
            typed: The key.
            answer: Whether it confirms.
        """
        master, slave = pty.openpty()
        with os.fdopen(slave) as terminal:
            monkeypatch.setattr(sys, "stdin", terminal)
            os.write(master, typed)

            assert flash.confirm() is answer
        os.close(master)
        assert capsys.readouterr().err == "Continue? [y/N] "


class TestWriteAndVerify:
    """The privileged step writes, then reads the card back."""

    @pytest.fixture
    def card(self, tmp_path: Path, run_mocks: SubprocessMocks) -> Callable[..., int]:
        """Give a function that runs the step against a file standing for the card.

        Args:
            tmp_path: Holds the image and the card.
            run_mocks: Mocks blockdev.

        Returns:
            A function taking the card's path and the blockdev mock's answers, returning the exit status.
        """
        self.image = tmp_path / "x.wic.bz2"
        self.image.write_bytes(bz2.compress(IMAGE_BYTES))
        self.device = tmp_path / "card"
        self.device.write_bytes(b"")
        self.run_mocks = run_mocks

        def run(flush: int = 0, reread: int = 0, after_flush: Callable[[], None] | None = None) -> int:
            """Run the step.

            Args:
                flush: The exit status of `blockdev --flushbufs`.
                reread: The exit status of `blockdev --rereadpt`.
                after_flush: Something that happens to the card or the image while its cache is dropped.

            Returns:
                The exit status.
            """

            def blockdev(argv: list[str], _kwargs: dict[str, object]) -> subprocess.CompletedProcess[Any]:
                """Answer one blockdev call.

                Args:
                    argv: The command.
                    _kwargs: The keyword arguments, unused.

                Returns:
                    The finished command.
                """
                if argv[1] == "--flushbufs" and after_flush:
                    after_flush()
                return finished(argv, flush if argv[1] == "--flushbufs" else reread)

            run_mocks.answers["blockdev"] = blockdev
            return flash.write_and_verify(str(self.image), str(self.device))

        return run

    def test_a_card_that_matches_is_reported_and_holds_the_image(
        self, card: Callable[..., int], capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The card holds the decompressed image, and the read-back covers its whole length.

        Args:
            card: Runs the step.
            capsys: Captures the output.
        """
        assert card() == 0

        assert self.device.read_bytes() == IMAGE_BYTES
        assert (
            capsys.readouterr().out
            == f"Verifying {len(IMAGE_BYTES)} bytes read back from {self.device}...\nThe card matches the image.\n"
        )
        assert [call[:2] for call in self.run_mocks.calls] == [
            ["blockdev", "--flushbufs"],
            ["blockdev", "--rereadpt"],
        ]

    def test_a_card_longer_than_the_image_still_matches(self, card: Callable[..., int]) -> None:
        """Only the image's length is compared.

        Args:
            card: Runs the step.
        """
        self.device.write_bytes(b"\xff" * (len(IMAGE_BYTES) + 10))

        assert card() == 0

    def test_a_partition_table_that_cannot_be_reread_only_warns(
        self, card: Callable[..., int], capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The card is still verified.

        Args:
            card: Runs the step.
            capsys: Captures the output.
        """
        assert card(reread=1) == 0

        assert (
            "Warning: could not re-read the partition table -- replug the card to see its partitions"
            in capsys.readouterr().err
        )

    def test_a_cache_that_cannot_be_dropped_fails_before_the_read_back(
        self, card: Callable[..., int], capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A read through the cache would verify nothing.

        Args:
            card: Runs the step.
            capsys: Captures the output.
        """
        assert card(flush=1) == 1

        captured = capsys.readouterr()
        assert "the card's cached blocks could not be dropped" in captured.err
        assert "Verifying" not in captured.out

    @pytest.mark.parametrize("damage", ["flip", "truncate"])
    def test_a_card_that_differs_from_the_image_fails(
        self, card: Callable[..., int], capsys: pytest.CaptureFixture[str], damage: str
    ) -> None:
        """A changed byte and a short card both differ.

        Args:
            card: Runs the step.
            capsys: Captures the output.
            damage: What happens to the card after it was written.
        """

        def corrupt() -> None:
            """Damage the card."""
            data = self.device.read_bytes()
            self.device.write_bytes(b"X" + data[1:] if damage == "flip" else data[:-1])

        assert card(after_flush=corrupt) == 1
        assert "Error: the card differs from the image." in capsys.readouterr().err

    def test_a_card_or_image_that_cannot_be_read_back_fails(
        self, card: Callable[..., int], capsys: pytest.CaptureFixture[str]
    ) -> None:
        """An image that vanishes after the write cannot be compared.

        Args:
            card: Runs the step.
            capsys: Captures the output.
        """
        assert card(after_flush=self.image.unlink) == 1
        assert "Error: the card or the image could not be read." in capsys.readouterr().err

    @pytest.mark.parametrize("content", [b"not bzip2 data", bz2.compress(IMAGE_BYTES)[:-20]])
    def test_an_image_that_cannot_be_decompressed_fails_before_anything_is_written(
        self, card: Callable[..., int], capsys: pytest.CaptureFixture[str], content: bytes
    ) -> None:
        """A bad or truncated image is an error, and the card stays as it was.

        Args:
            card: Runs the step.
            capsys: Captures the output.
            content: What the image holds.
        """
        self.image.write_bytes(content)
        self.device.write_bytes(b"old")

        assert card() == 1
        assert "Error: writing the card failed:" in capsys.readouterr().err
        assert self.device.read_bytes() == b"old"
        assert self.run_mocks.calls == []

    def test_a_card_that_cannot_be_opened_fails(
        self, card: Callable[..., int], capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A device that cannot be written is an error.

        Args:
            card: Runs the step.
            capsys: Captures the output.
        """
        self.device.unlink()
        self.device.mkdir()

        assert card() == 1
        assert "Error: writing the card failed:" in capsys.readouterr().err


def test_run_as_a_script_exits_with_the_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """The script's exit status is the tool's.

    Args:
        monkeypatch: Gives the script its command line.
    """
    monkeypatch.setattr(sys, "argv", [flash.__file__])

    with pytest.raises(SystemExit) as raised:
        runpy.run_path(flash.__file__, run_name="__main__")

    assert raised.value.code == 2
