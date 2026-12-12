"""Host suite: the built image's RAUC `compatible` is `autonomos-<machine>`, on every board.

The value is locked into a device once flashed, so the built artifact is checked, not the recipe's placeholder.
"""

import configparser
from pathlib import Path

import just_values


def test_rauc_compatible_is_the_machine(rootfs: Path) -> None:
    """The rootfs `etc/rauc/system.conf` names its `compatible` in [system], as `autonomos-<machine>`.

    Args:
        rootfs: the unpacked root filesystem of the built image.
    """
    expected = "autonomos-" + just_values.evaluate("machine")
    conf = configparser.ConfigParser(strict=True, interpolation=None)
    conf.optionxform = lambda optionstr: optionstr
    conf.read_string((rootfs / "etc" / "rauc" / "system.conf").read_text())

    assert conf.has_option("system", "compatible"), "etc/rauc/system.conf has no [system] compatible"
    actual = conf.get("system", "compatible")
    assert actual == expected, f"compatible is {actual!r}, expected {expected!r} (an unreplaced placeholder?)"
