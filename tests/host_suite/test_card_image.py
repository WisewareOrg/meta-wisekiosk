"""Host suite: the built card image's first partition is one any computer reads, and holds the network settings."""

import bz2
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
# where boot.cmd.in keeps its copy of the slot settings, outside any partition
BACKUP_SECTOR = 0x800


class TestNetworkSettingsOnTheCard:
    """TST039<!-- Network settings on the card image -->: the first partition is FAT and holds the settings files."""

    def test_the_first_partition_is_a_fat_holding_the_network_settings(self, tmp_path: Path) -> None:
        """A first partition not typed FAT, not FAT, or lacking a settings file leaves an operator nothing to edit.

        Args:
            tmp_path: where the first partition's bytes are written.
        """
        wic = Path(just_values.evaluate("wic-file"))
        assert wic.is_file(), f"no built card image at {wic}; the suite runs after the build"
        partition = tmp_path / "partition1.img"
        # MBR entry: status, CHS start, type, CHS end, first LBA, sector count.
        with bz2.open(wic, "rb") as card:
            _, _, type_byte, _, first_lba, sectors = struct.unpack_from(
                "<B3sB3sII", card.read(SECTOR), FIRST_ENTRY_OFFSET
            )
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
        assert first_lba > BACKUP_SECTOR, (
            f"the first partition starts at sector {first_lba}, so the boot script's write to sector {BACKUP_SECTOR} "
            "would overwrite it"
        )
