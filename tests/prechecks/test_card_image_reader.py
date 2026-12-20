"""`card_image` reads a card image's first partition and 7-Zip's listing of it, and says so loudly when it cannot."""

import bz2
import struct
import subprocess
from pathlib import Path

import pytest
from repo_tree import ROOT

SECTOR = 512
FIRST_PAYLOAD = bytes(range(256)) * 6
SECOND_PAYLOAD = b"\xff" * (2 * SECTOR)
FIRST_LBA = 1
SECOND_LBA = 4
OTHER_SLOT_TYPE = 0x07

KIOSK_CONF_ENTRY = """Path = config/kiosk.conf
Folder = -
Size = 50
Packed Size = 8192
Modified = 2011-04-05 23:00:00
Attributes = A
Short Name = KIOSK~1.CON

"""

# Captured output, not a pin: 7-Zip 26.06 `7zz l -slt` on partition 1 of the raspberrypi0-wifi card, trimmed
# to the header and a few entries: a root file, the config folder, the four site files and a nested file.
LISTING_7Z_26_06_RPI0_WIFI = (
    """
7-Zip (z) 26.06 (x64) : Copyright (c) 1999-2026 Igor Pavlov : 2026-11-06

Listing archive: partition.img

--
Path = partition.img
Type = FAT
File System = FAT16
Label = boot

----------
Path = boot.scr
Folder = -
Size = 1392
Packed Size = 8192
Modified = 2011-04-05 23:00:00
Attributes = A
Short Name = boot.scr

Path = config
Folder = +
Size =
Packed Size =
Modified = 2011-04-05 23:00:00
Attributes = D
Short Name = config

Path = config/hostname
Folder = -
Size = 10
Packed Size = 8192
Modified = 2011-04-05 23:00:00
Attributes = A
Short Name = hostname

Path = config/resolv.conf
Folder = -
Size = 21
Packed Size = 8192
Modified = 2011-04-05 23:00:00
Attributes = A
Short Name = RESOLV~1.CON

"""
    + KIOSK_CONF_ENTRY
    + """Path = config/wpa_supplicant.conf
Folder = -
Size = 153
Packed Size = 8192
Modified = 2011-04-05 23:00:00
Attributes = A
Short Name = WPA_SU~1.CON

Path = overlays/imx477.dtbo
Folder = -
Size = 3795
Packed Size = 8192
Modified = 2011-04-05 23:00:00
Attributes = A
Short Name = IMX477~1.DTB

"""
)
SITE_FILES = ("wpa_supplicant.conf", "hostname", "resolv.conf", "kiosk.conf")
SITE_PATHS = frozenset(f"config/{name}" for name in SITE_FILES)


class TestCardImageReader:
    """The measuring module reports each defect of a card image and accepts the variants a valid one can take."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Make `card_image` importable, as the other prechecks make `just_values`, and keep a scratch directory.

        Args:
            tmp_path: where each test builds its images.
            monkeypatch: puts `tests/` on the import path.
        """
        monkeypatch.syspath_prepend(str(ROOT / "tests"))
        import card_image

        self.card_image = card_image
        self.tmp_path = tmp_path

    def compressed_image(self, first_type: int = 0x0C, signature: bytes = b"\x55\xaa", keep: int | None = None) -> Path:
        """Build a bz2 image whose first two partition entries hold different payloads.

        Args:
            first_type: the first entry's type byte.
            signature: the two bytes that end the first sector.
            keep: how many leading bytes of the image to keep, or None for all of it.

        Returns:
            The image's path.
        """
        first = struct.pack("<B3sB3sII", 0, b"\0\0\0", first_type, b"\0\0\0", FIRST_LBA, len(FIRST_PAYLOAD) // SECTOR)
        second = struct.pack(
            "<B3sB3sII", 0, b"\0\0\0", OTHER_SLOT_TYPE, b"\0\0\0", SECOND_LBA, len(SECOND_PAYLOAD) // SECTOR
        )
        table = first + second
        mbr = bytes(446) + table + bytes(32) + signature
        assert len(mbr) == SECTOR, "the constructed MBR is not one sector"
        gap = bytes(SECTOR * SECOND_LBA - SECTOR - len(FIRST_PAYLOAD))
        path = self.tmp_path / "card.img.bz2"
        path.write_bytes(bz2.compress((mbr + FIRST_PAYLOAD + gap + SECOND_PAYLOAD)[:keep]))
        return path

    def test_reads_exactly_the_first_entrys_bytes(self) -> None:
        """Reading another slot's bytes, or a wrong length, would check a partition the board never mounts."""
        card = self.compressed_image()
        into = self.tmp_path / "first.img"

        self.card_image.read_first_partition(card, into)

        assert into.read_bytes() == FIRST_PAYLOAD, "the extracted bytes are not exactly the first entry's partition"

    @pytest.mark.parametrize("type_byte", [0x0C, 0x83])
    def test_reads_the_first_entrys_type_byte(self, type_byte: int) -> None:
        """A type byte read wrongly, or not at all for a non-FAT type, hides a card that Windows would not read.

        Args:
            type_byte: the first entry's type, written into the image.
        """
        card = self.compressed_image(first_type=type_byte)

        first = self.card_image.read_first_partition(card, self.tmp_path / "first.img")

        assert first.type_byte == type_byte, f"read type {first.type_byte:#04x}, the image holds {type_byte:#04x}"

    @pytest.mark.parametrize(
        ("signature", "keep", "message"),
        [
            pytest.param(b"\x00\x00", None, "no partition table read", id="no_signature"),
            pytest.param(b"\x55\xaa", 100, "no partition table read", id="shorter_than_a_sector"),
            pytest.param(
                b"\x55\xaa", 2 * SECTOR, "ends inside the first partition", id="ends_inside_the_first_partition"
            ),
        ],
    )
    def test_an_image_without_a_whole_first_partition_raises(
        self, signature: bytes, keep: int | None, message: str
    ) -> None:
        """An image with no partition table, or a cut-off partition, read as a card blames the card for a bad build.

        Args:
            signature: the two bytes that end the first sector.
            keep: how many leading bytes of the image to keep, or None for all of it.
            message: what the raised error says.
        """
        card = self.compressed_image(signature=signature, keep=keep)

        with pytest.raises(ValueError, match=message):
            self.card_image.read_first_partition(card, self.tmp_path / "first.img")

    @pytest.mark.parametrize(
        ("old", "new", "filesystem", "paths"),
        [
            pytest.param("", "", "FAT", SITE_PATHS, id="the_captured_card"),
            pytest.param(KIOSK_CONF_ENTRY, "", "FAT", SITE_PATHS - {"config/kiosk.conf"}, id="a_missing_site_file"),
            pytest.param("Type = FAT\n", "Type = Ext\n", "Ext", SITE_PATHS, id="a_non_fat_filesystem"),
        ],
    )
    def test_parses_the_listing_of_a_captured_card(
        self, old: str, new: str, filesystem: str, paths: frozenset[str]
    ) -> None:
        """A parse that misses the filesystem or a site file, or invents either, passes or fails the wrong card.

        Args:
            old: the part of the capture to edit, or empty for none.
            new: what replaces it.
            filesystem: the filesystem the edited listing names.
            paths: the files under config/ the edited listing holds.
        """
        assert old in LISTING_7Z_26_06_RPI0_WIFI, "the capture no longer holds the part this case edits"
        listing = LISTING_7Z_26_06_RPI0_WIFI.replace(old, new) if old else LISTING_7Z_26_06_RPI0_WIFI

        parsed_filesystem, parsed_paths = self.card_image.parse_listing(listing)

        assert parsed_filesystem == filesystem, (
            f"parsed filesystem {parsed_filesystem!r}, the listing names {filesystem!r}"
        )
        assert parsed_paths == paths, f"parsed the paths {sorted(parsed_paths)}, the listing holds {sorted(paths)}"

    @pytest.mark.parametrize("missing", ["Type = FAT\n", "----------\n"])
    def test_drifted_output_raises(self, missing: str) -> None:
        """A 7-Zip whose output changed shape is a tool fault, and reading it as a bad card blames the card.

        Args:
            missing: the part of the listing that the drifted output lacks.
        """
        assert missing in LISTING_7Z_26_06_RPI0_WIFI, "the capture no longer holds the part this case removes"
        listing = LISTING_7Z_26_06_RPI0_WIFI.replace(missing, "")

        with pytest.raises(ValueError):
            self.card_image.parse_listing(listing)

    def test_a_partition_7zip_cannot_open_raises_with_its_stderr(self) -> None:
        """A partition 7-Zip cannot open must be 7-Zip's error, never a card finding the check made up."""
        zeroed = self.tmp_path / "zeroed.img"
        zeroed.write_bytes(bytes(4096))

        with pytest.raises(subprocess.CalledProcessError) as raised:
            self.card_image.list_partition(zeroed)

        assert raised.value.returncode == 2, f"7-Zip exited {raised.value.returncode}, not its fatal-error status 2"
        assert "Cannot open the file as archive" in raised.value.stderr, f"7-Zip's stderr was {raised.value.stderr!r}"
