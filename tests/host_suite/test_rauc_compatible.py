"""Host suite: the built image's RAUC `compatible` is `autonomos-<machine>`, on every board.

The value is locked into a device once flashed, so the built artifact is checked, not the recipe's placeholder.
"""

import re
from pathlib import Path

import just_values


def test_rauc_compatible_is_the_machine(rootfs: Path) -> None:
    """The rootfs `etc/rauc/system.conf` names its `compatible` once, as `autonomos-<machine>`.

    Args:
        rootfs: the unpacked root filesystem of the built image.
    """
    expected = "autonomos-" + just_values.evaluate("machine")
    text = (rootfs / "etc" / "rauc" / "system.conf").read_text()

    values = re.findall(r"^compatible\s*=\s*(.*?)\s*$", text, flags=re.MULTILINE)

    assert len(values) == 1, f"expected exactly one compatible line in etc/rauc/system.conf, found {values}"
    assert values[0] == expected, f"compatible is {values[0]!r}, expected {expected!r} (an unreplaced placeholder?)"
