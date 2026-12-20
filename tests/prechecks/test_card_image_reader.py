"""`card_image` reads a card image's first partition and 7-Zip's listing of it, and says so loudly when it cannot."""

import bz2
import struct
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
SITE_PATHS = frozenset({"config/hostname", "config/resolv.conf", "config/kiosk.conf", "config/wpa_supplicant.conf"})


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

    def compressed_image(self, first_type: int = 0x0C, signature: bytes = b"\x55\xaa") -> Path:
        """Build a bz2 image whose first two partition entries hold different payloads.

        Args:
            first_type: the first entry's type byte.
            signature: the two bytes that end the first sector.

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
        path.write_bytes(bz2.compress(mbr + FIRST_PAYLOAD + gap + SECOND_PAYLOAD))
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

    def test_an_image_without_a_partition_table_raises(self) -> None:
        """An image with no partition table read as a type would be judged as a card with a wrong layout."""
        card = self.compressed_image(signature=b"\x00\x00")

        with pytest.raises(ValueError, match="no partition table read"):
            self.card_image.read_first_partition(card, self.tmp_path / "first.img")

    def test_parses_the_listing_of_todays_card(self) -> None:
        """A parse that misses the filesystem or a site file would fail a card that holds both."""
        filesystem, paths = self.card_image.parse_listing(LISTING_7Z_26_06_RPI0_WIFI)

        assert filesystem == "FAT", f"parsed filesystem {filesystem!r} from a listing of Type = FAT"
        assert paths == SITE_PATHS, f"parsed the paths {sorted(paths)}, the card lists {sorted(SITE_PATHS)}"

    def test_a_missing_site_file_is_absent_from_the_paths(self) -> None:
        """A parse that invents a file a card lacks would pass a card with no kiosk.conf."""
        assert KIOSK_CONF_ENTRY in LISTING_7Z_26_06_RPI0_WIFI, "the capture no longer holds the kiosk.conf entry"
        listing = LISTING_7Z_26_06_RPI0_WIFI.replace(KIOSK_CONF_ENTRY, "")

        _, paths = self.card_image.parse_listing(listing)

        assert paths == SITE_PATHS - {"config/kiosk.conf"}, f"parsed the paths {sorted(paths)}"

    def test_a_non_fat_filesystem_is_reported_by_name(self) -> None:
        """A filesystem other than FAT reported as FAT would pass a card Windows cannot read."""
        assert "Type = FAT\n" in LISTING_7Z_26_06_RPI0_WIFI, "the capture no longer holds the Type line"
        listing = LISTING_7Z_26_06_RPI0_WIFI.replace("Type = FAT\n", "Type = Ext\n")

        filesystem, _ = self.card_image.parse_listing(listing)

        assert filesystem == "Ext", f"parsed filesystem {filesystem!r} from a listing of Type = Ext"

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
