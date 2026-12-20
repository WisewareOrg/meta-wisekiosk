"""Measures a card image's first partition and 7-Zip's listing of it; it judges nothing."""

import bz2
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

SECTOR = 512
MBR_SIGNATURE = b"\x55\xaa"
FIRST_ENTRY_OFFSET = 446
CHUNK = 1 << 20


@dataclass(frozen=True)
class FirstPartition:
    """The first partition-table entry of a card image, and its bytes.

    Attributes:
        type_byte: the entry's partition type.
        image: the file holding exactly the entry's bytes.
    """

    type_byte: int
    image: Path


@dataclass(frozen=True)
class Listing:
    """7-Zip's listing of a partition.

    Attributes:
        filesystem: the archive's `Type =` value.
        paths: the file paths under `config/`, as listed.
    """

    filesystem: str
    paths: frozenset[str]


def read_first_partition(compressed: Path, into: Path) -> FirstPartition:
    """Read the first MBR entry of a bz2-compressed card image and write that partition's bytes.

    Args:
        compressed: the `.bz2` card image.
        into: where the first partition's bytes are written.

    Returns:
        The entry's type byte and `into`.

    Raises:
        ValueError: the image's first sector does not end in the MBR signature.
    """
    with bz2.open(compressed, "rb") as source:
        mbr = source.read(SECTOR)
        if len(mbr) != SECTOR or mbr[-2:] != MBR_SIGNATURE:
            raise ValueError("no partition table read")
        _, _, type_byte, _, first_lba, sectors = struct.unpack_from("<B3sB3sII", mbr, FIRST_ENTRY_OFFSET)
        source.seek(first_lba * SECTOR)
        remaining = sectors * SECTOR
        with into.open("wb") as out:
            while remaining:
                block = source.read(min(CHUNK, remaining))
                if not block:
                    raise ValueError("the image ends inside the first partition")
                out.write(block)
                remaining -= len(block)
    return FirstPartition(type_byte, into)


def parse_listing(text: str) -> tuple[str, frozenset[str]]:
    """Parse the output of `7zz l -slt` on a partition.

    Args:
        text: 7-Zip's output.

    Returns:
        The archive's `Type =` value, and the file paths under `config/`, as listed.

    Raises:
        ValueError: the output has no `Type =` header or no `----------` separator.
    """
    header, separator, body = text.partition("\n----------\n")
    if not separator:
        raise ValueError("7-Zip's listing has no ---------- separator")
    types = [line.removeprefix("Type = ") for line in header.splitlines() if line.startswith("Type = ")]
    if not types:
        raise ValueError("7-Zip's listing has no Type = header")
    paths = set()
    for entry in body.split("\n\n"):
        fields = dict(line.split(" = ", 1) for line in entry.splitlines() if " = " in line)
        path = fields.get("Path", "")
        if fields.get("Folder") == "-" and path.startswith("config/"):
            paths.add(path)
    return types[0], frozenset(paths)


def list_partition(image: Path) -> Listing:
    """List a partition image with the pinned 7-Zip.

    Args:
        image: the partition's bytes.

    Returns:
        The partition's filesystem and its files under `config/`.

    Raises:
        subprocess.CalledProcessError: 7-Zip could not open the partition; it carries 7-Zip's stderr.
        ValueError: 7-Zip's output has drifted from the shape `parse_listing` reads.
    """
    run = subprocess.run(
        ["mise", "exec", "--", "7zz", "l", "-slt", str(image)], capture_output=True, text=True, check=True
    )
    filesystem, paths = parse_listing(run.stdout)
    return Listing(filesystem, paths)
