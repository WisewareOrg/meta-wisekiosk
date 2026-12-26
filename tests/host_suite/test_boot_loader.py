"""Host suite: the built U-Boot can restart a board whose kernel hangs."""

from pathlib import Path

import just_values

# the device tree name U-Boot's driver for the Raspberry Pi's watchdog matches
WATCHDOG = b"brcm,bcm2835-pm-wdt"


def test_the_boot_loader_has_the_watchdog_driver() -> None:
    """Without the driver, which serves SRS023, an image whose kernel hangs early never gives way to the other.

    A U-Boot upgrade that renames the setting would drop it from the build without an error.
    """
    boot_loader = Path(just_values.evaluate("deploy-dir")) / "u-boot.bin"

    assert WATCHDOG in boot_loader.read_bytes(), f"{boot_loader} does not contain {WATCHDOG.decode()}"
