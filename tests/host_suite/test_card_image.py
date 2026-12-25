"""Host suite: the built card image's first partition is one any computer reads, and holds the network settings."""

import bz2
import re
import struct
import subprocess
from pathlib import Path

import just_values

# Windows SDK winioctl.h: PARTITION_FAT_12, FAT_16, HUGE, FAT32, FAT32_XINT13, XINT13.
FAT_TYPES = frozenset({0x01, 0x04, 0x06, 0x0B, 0x0C, 0x0E})
SITE_FILES = ("wpa_supplicant.conf", "hostname", "resolv.conf", "kiosk.conf")
SECTOR = 512
FIRST_ENTRY_OFFSET = 446
CHUNK = 1 << 20
BOOT_SCRIPT = Path(__file__).resolve().parents[2] / "meta-wisekiosk/recipes-bsp/u-boot/files/boot.cmd.in"


def built_card_image() -> Path:
    """Find the build's card image.

    Returns:
        Its path.
    """
    wic = Path(just_values.evaluate("wic-file"))
    assert wic.is_file(), f"no built card image at {wic}; the suite runs after the build"
    return wic


def first_partition(card: bz2.BZ2File) -> tuple[int, int, int]:
    """Read the first partition's MBR entry: status, CHS start, type, CHS end, first LBA, sector count.

    Args:
        card: the card image, at its start.

    Returns:
        The partition's type, its first sector, and its number of sectors.
    """
    _, _, type_byte, _, first_lba, sectors = struct.unpack_from("<B3sB3sII", card.read(SECTOR), FIRST_ENTRY_OFFSET)
    return type_byte, first_lba, sectors


class TestNetworkSettingsOnTheCard:
    """TST039<!-- Network settings on the card image -->: the first partition is FAT and holds the settings files."""

    def test_the_first_partition_is_a_fat_holding_the_network_settings(self, tmp_path: Path) -> None:
        """A first partition not typed FAT, not FAT, or lacking a settings file leaves an operator nothing to edit.

        Args:
            tmp_path: where the first partition's bytes are written.
        """
        partition = tmp_path / "partition1.img"
        with bz2.open(built_card_image(), "rb") as card:
            type_byte, first_lba, sectors = first_partition(card)
            card.seek(first_lba * SECTOR)
            remaining = sectors * SECTOR
            with partition.open("wb") as out:
                while remaining:
                    block = card.read(min(CHUNK, remaining))
                    assert block, "the card image ends inside its first partition"
                    out.write(block)
                    remaining -= len(block)

        listing = subprocess.run(
            ["mise", "exec", "--", "7zz", "l", "-slt", str(partition)], capture_output=True, text=True, check=True
        ).stdout.splitlines()

        assert type_byte in FAT_TYPES, (
            f"the first partition's type is {type_byte:#04x}, not one of {[f'{t:#04x}' for t in sorted(FAT_TYPES)]}"
        )
        assert "Type = FAT" in listing, "7-Zip does not list the first partition as FAT"
        missing = [name for name in SITE_FILES if f"Path = config/{name}" not in listing]
        assert missing == [], f"the first partition's config/ directory lacks {missing}"


def test_the_first_partition_starts_after_the_backup_sector() -> None:
    """The boot script's backup of the slot settings, which serves SRS022, is written outside any partition.

    The sector is read from the script. The partition layout comes from another repository, so a change there could
    move the first partition onto it, and a start would then overwrite that partition.
    """
    used = set(re.findall(r"\bmmc (?:read|write) \S+ (0x[0-9a-f]+) 1\b", BOOT_SCRIPT.read_text()))
    with bz2.open(built_card_image(), "rb") as card:
        _, first_lba, _ = first_partition(card)

    assert len(used) == 1, f"{BOOT_SCRIPT.name} reads and writes its backup at {used}, not at one sector"
    backup_sector = int(used.pop(), 16)
    assert first_lba > backup_sector, (
        f"the first partition starts at sector {first_lba}, so the boot script's write to sector {backup_sector} "
        "would overwrite it"
    )
