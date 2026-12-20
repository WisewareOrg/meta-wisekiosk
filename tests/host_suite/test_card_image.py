"""Host suite: the built card image's first partition is one any computer reads, and holds the network settings."""

from pathlib import Path

import card_image
import just_values
import pytest

# Windows SDK winioctl.h: PARTITION_FAT_12, FAT_16, HUGE, FAT32, FAT32_XINT13, XINT13.
FAT_TYPES = frozenset({0x01, 0x04, 0x06, 0x0B, 0x0C, 0x0E})
SITE_FILES = ("wpa_supplicant.conf", "hostname", "resolv.conf", "kiosk.conf")


@pytest.fixture(scope="module")
def first_partition(tmp_path_factory: pytest.TempPathFactory) -> card_image.FirstPartition:
    """Read the built card image's first partition once per module.

    Args:
        tmp_path_factory: where the partition's bytes are written.

    Returns:
        The first partition's type byte and the file holding its bytes.
    """
    wic = Path(just_values.evaluate("wic-file"))
    assert wic.is_file(), f"no built card image at {wic}; the suite runs after the build"
    return card_image.read_first_partition(wic, tmp_path_factory.mktemp("card") / "partition1.img")


class TestNetworkSettingsOnTheCard:
    """TST039<!-- Network settings on the card image -->: the first partition is FAT and holds the settings files."""

    @pytest.fixture(autouse=True)
    def setup(self, first_partition: card_image.FirstPartition) -> None:
        """Keep the card image's first partition.

        Args:
            first_partition: the first partition's type byte and bytes.
        """
        self.partition = first_partition

    def test_the_first_partition_is_typed_fat(self) -> None:
        """A first partition typed other than FAT is one Windows does not offer to read."""
        type_byte = self.partition.type_byte

        assert type_byte in FAT_TYPES, (
            f"the first partition's type is {type_byte:#04x}, not one of {[f'{t:#04x}' for t in sorted(FAT_TYPES)]}"
        )

    def test_the_first_partition_is_a_fat_filesystem_holding_the_network_settings(self) -> None:
        """A first partition that is not FAT, or lacks a settings file, leaves an operator nothing to edit."""
        listing = card_image.list_partition(self.partition.image)

        missing = [name for name in SITE_FILES if f"config/{name}" not in listing.paths]
        assert listing.filesystem == "FAT", f"the first partition's filesystem is {listing.filesystem!r}, not FAT"
        assert missing == [], f"the first partition's config/ directory lacks {missing}"
