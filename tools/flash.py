#!/usr/bin/env python3
"""Flash the WIC image to an SD card, once the image is shown to bake the fleet keyring.

  tools/flash.py <device> <wic.bz2> <rootfs.ext4> <fleet-cert>

Checks, in order: the device is a block device and sysfs reports it removable (no override); the
image exists; the .ext4 and the .wic.bz2 come from one build (their timestamps match); the keyring
baked into the .ext4 has the fleet cert's fingerprint; the reproducibility gate on the .ext4. It
then asks, and makes one privileged call that writes the image, re-reads the partition table
and compares the card with the image over the image's whole length. A wrong keyring cannot
be repaired over the air, so every check fails closed.

Exit: 0 flashed; 2 an argument missing; 1 any refusal or failure.
"""

import bz2
import os
import re
import shutil
import stat
import subprocess
import sys
import termios
import tty
from collections.abc import Sequence
from pathlib import Path

import toolkit
from toolkit import RefusalError

HERE = Path(__file__).resolve().parent
SYSFS_BLOCK = Path("/sys/block")
CHUNK = 4 * 1024 * 1024
STAMP = re.compile(r".*rootfs-([0-9]{8,})\..*")
WRITE_AND_VERIFY = "--write-and-verify"


def check_device(device: str) -> None:
    """Refuse a device that is not a removable block device.

    Args:
        device: The device path.

    Raises:
        RefusalError: The device is not a block device, or sysfs does not report it removable.
    """
    try:
        is_block = stat.S_ISBLK(os.stat(device).st_mode)
    except OSError:
        is_block = False
    if not is_block:
        raise RefusalError([f"Error: Device not found or not a block device: {device}"])
    try:
        removable = (SYSFS_BLOCK / os.path.basename(os.path.realpath(device)) / "removable").read_text()
    except OSError:
        removable = ""
    if removable.rstrip("\n") != "1":
        raise RefusalError(
            [
                f"Error: {device} is not a removable device (sysfs removable is not 1) -- refusing to write to it.",
                "Use a USB card reader; a built-in slot that reports removable=0 cannot be flashed.",
            ]
        )


def build_stamp(path: str) -> str:
    """Read the build timestamp out of an image's file name.

    Args:
        path: The image path, symlinks followed.

    Returns:
        The digits after `rootfs-`, or empty.
    """
    found = STAMP.fullmatch(os.path.basename(os.path.realpath(path)))
    return found[1] if found else ""


def check_inputs(image: str, rootfs: str, fleet_cert: str) -> None:
    """Refuse an image, rootfs or cert that is missing, and a rootfs from another build than the image.

    Args:
        image: The .wic.bz2 path.
        rootfs: The .ext4 path.
        fleet_cert: The fleet certificate path.

    Raises:
        RefusalError: An input is missing, debugfs is, or the image and the rootfs come from two builds.
    """
    if not os.path.isfile(image):
        raise RefusalError([f"Error: Image not found: {image}", "Did you run 'just build' first?"])
    if not os.path.isfile(fleet_cert):
        raise RefusalError([f"Error: fleet cert not found: {fleet_cert}"])
    if not os.path.isfile(rootfs):
        raise RefusalError([f"Error: rootfs not found: {rootfs}"])
    if shutil.which("debugfs") is None:
        raise RefusalError(["Error: debugfs missing -- cannot verify the keyring; refusing to flash"])
    image_stamp, rootfs_stamp = build_stamp(image), build_stamp(rootfs)
    if not image_stamp or image_stamp != rootfs_stamp:
        raise RefusalError(
            [
                "Error: cannot tie the rootfs to the image being flashed",
                f"  image  build: {image_stamp or 'unknown'}",
                f"  rootfs build: {rootfs_stamp or 'unknown'}",
                "One is stale. Re-run 'just build' so both come from one build.",
            ]
        )


def check_keyring(rootfs: str, fleet_cert: str) -> str:
    """Refuse a rootfs whose baked keyring is not the fleet cert.

    Args:
        rootfs: The .ext4 path.
        fleet_cert: The fleet certificate path.

    Returns:
        The fingerprint both hold.

    Raises:
        RefusalError: Either certificate is unreadable, or the two differ.
    """
    wanted, openssl_said = toolkit.fingerprint_run(["-in", fleet_cert])
    keyring = toolkit.baked_keyring(rootfs)
    baked = toolkit.fingerprint(keyring.stdout)
    if not wanted:
        raise RefusalError(
            [
                "-- openssl reported: --",
                *openssl_said.splitlines()[:3],
                "Error: cannot read a certificate from the fleet cert:",
                f"  {fleet_cert}",
                "Unparseable -- truncated, empty, or not PEM. Refusing to flash: with",
                "no cert there is nothing to verify the card against. Check the file,",
                "or that fleet-key in the Justfile names the right key.",
            ]
        )
    if not baked:
        raise RefusalError(
            [
                "-- debugfs reported: --",
                *toolkit.text(keyring.stderr).splitlines()[:3],
                "Error: no readable certificate at /etc/rauc/keyring.pem in:",
                f"  {rootfs}",
                "Truncated, not an ext4, or built without the RAUC keyring recipe.",
                "Refusing to flash: a wrong keyring cannot be repaired over the air.",
            ]
        )
    if baked != wanted:
        raise RefusalError(
            [
                "Error: the image does not bake the fleet keyring -- refusing to flash.",
                f"  baked   : {baked}",
                f"  expected: {wanted}",
                f"  expected cert: {fleet_cert}",
                "This card would boot a unit that rejects every fleet update, with no",
                "OTA repair. Rebuild against the fleet key, or check that fleet-key in",
                "the Justfile still names the key the fleet trusts.",
            ]
        )
    return baked


def confirm() -> bool:
    """Ask for one key and judge it.

    Returns:
        Whether the answer is y or Y; end of input declines.
    """
    stream = sys.stdin
    if stream.isatty():
        sys.stderr.write("Continue? [y/N] ")
        sys.stderr.flush()
        fd = stream.fileno()
        saved = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd, termios.TCSANOW)
            reply = os.read(fd, 1).decode(errors="replace")
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)
    else:
        reply = stream.read(1)
    print()
    return reply in ("y", "Y")


def decompressed_length(image: str) -> int:
    """Count the bytes the image decompresses to.

    Args:
        image: The .wic.bz2 path.

    Returns:
        The length.
    """
    total = 0
    with bz2.open(image, "rb") as source:
        while chunk := source.read(CHUNK):
            total += len(chunk)
    return total


def write_image(image: str, device: str) -> None:
    """Write the decompressed image to the device and flush it.

    Args:
        image: The .wic.bz2 path.
        device: The block device.
    """
    written = 0
    with bz2.open(image, "rb") as source, open(device, "wb", buffering=0) as card:
        while chunk := source.read(CHUNK):
            card.write(chunk)
            written += len(chunk)
            sys.stderr.write(f"\r{written // (1024 * 1024)} MiB written")
        os.fsync(card.fileno())
    sys.stderr.write("\n")


def card_matches(image: str, device: str, length: int) -> bool:
    """Compare the card with the decompressed image over the image's length.

    Args:
        image: The .wic.bz2 path.
        device: The block device.
        length: The decompressed length.

    Returns:
        Whether every byte matches; a card shorter than the image does not.
    """
    remaining = length
    with bz2.open(image, "rb") as source, open(device, "rb") as card:
        while remaining and (chunk := source.read(min(CHUNK, remaining))):
            if card.read(len(chunk)) != chunk:
                return False
            remaining -= len(chunk)
    return not remaining


def write_and_verify(image: str, device: str) -> int:
    """Write the image, re-read the partition table, then read the card back and compare it. Runs as root.

    Args:
        image: The .wic.bz2 path.
        device: The block device.

    Returns:
        The exit status: 0 the card matches, 1 anything else.

    Raises:
        RefusalError: The device is not a removable block device.
    """
    check_device(device)
    try:
        length = decompressed_length(image)
        write_image(image, device)
    except (OSError, EOFError) as error:
        print(f"Error: writing the card failed: {error}", file=sys.stderr)
        return 1
    os.sync()
    if subprocess.run(["blockdev", "--flushbufs", device], check=False).returncode:
        print("Error: the card's cached blocks could not be dropped, so the card cannot be verified.", file=sys.stderr)
        return 1
    if subprocess.run(["blockdev", "--rereadpt", device], check=False).returncode:
        print(
            "Warning: could not re-read the partition table -- replug the card to see its partitions", file=sys.stderr
        )
    print(f"Verifying {length} bytes read back from {device}...")
    try:
        matches = card_matches(image, device, length)
    except (OSError, EOFError):
        print("Error: the card or the image could not be read.", file=sys.stderr)
        return 1
    if not matches:
        print("Error: the card differs from the image.", file=sys.stderr)
        return 1
    print("The card matches the image.")
    return 0


def flash(device: str, image: str, rootfs: str, fleet_cert: str) -> int:
    """Check the inputs, ask, and flash the card.

    Args:
        device: The block device.
        image: The .wic.bz2 path.
        rootfs: The .ext4 path.
        fleet_cert: The fleet certificate path.

    Returns:
        The exit status.

    Raises:
        RefusalError: A check refused.
    """
    check_device(device)
    check_inputs(image, rootfs, fleet_cert)
    print(f"verified: image bakes the fleet keyring ({check_keyring(rootfs, fleet_cert)})")
    if subprocess.run([HERE / "reproducibility-gate.py", "--image", rootfs], check=False).returncode:
        return 1
    print(f"Flashing {image} to {device}...")
    print(f"WARNING: This will overwrite all data on {device}!")
    if not confirm():
        raise RefusalError(["Aborted."])
    sudo = ["sudo", "-A"] if os.environ.get("SUDO_ASKPASS") else ["sudo"]
    code = subprocess.run(
        [*sudo, sys.executable, "-E", "-s", "-B", HERE / "flash.py", WRITE_AND_VERIFY, image, device], check=False
    ).returncode
    if code:
        return code
    toolkit.run_tool(["udevadm", "settle"])
    print(f"Done. Safe to eject {device}.")
    return 0


def main(argv: Sequence[str]) -> int:
    """Flash the card the arguments name.

    Args:
        argv: The arguments after the program's name.

    Returns:
        The exit status: 0 flashed, 2 bad usage, 1 any refusal or failure.
    """
    if len(argv) != 4 and not (len(argv) == 3 and argv[0] == WRITE_AND_VERIFY):
        print("usage: flash.py <device> <wic.bz2> <rootfs.ext4> <fleet-cert>", file=sys.stderr)
        return 2
    try:
        if argv[:1] == [WRITE_AND_VERIFY] and len(argv) == 3:
            return write_and_verify(argv[1], argv[2])
        return flash(*argv)
    except RefusalError as refusal:
        return refusal.emit()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
