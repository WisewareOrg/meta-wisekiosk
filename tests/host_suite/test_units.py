"""Host suite: every unit this layer ships verifies and is enabled the way systemd reads it.

systemd-analyze verify and systemctl is-enabled read the unpacked rootfs directly.
--recursive-errors=no is load-bearing: without it, verify fails a unit over a
generator-produced dependency (data.mount, from /etc/fstab) that a static extracted tree
never has, even though the named unit itself is fine.
"""

import glob
import shutil
import subprocess
from pathlib import Path


def shipped_units() -> list[str]:
    """List the basenames of every unit/timer file this layer's recipes ship.

    Returns:
        The basenames.
    """
    root = Path(__file__).resolve().parent.parent.parent
    names = []
    for pattern in ("*.service", "*.timer"):
        matches = glob.glob(str(root / "meta-wisekiosk" / "recipes-*" / "**" / pattern), recursive=True)
        names += [Path(match).name for match in matches]
    return names


def test_units_verify_and_are_enabled(rootfs: Path) -> None:
    """Every shipped unit passes `systemd-analyze verify` and reports enabled or static.

    Args:
        rootfs: the unpacked root filesystem of the built image.
    """
    for tool in ("systemd-analyze", "systemctl"):
        assert shutil.which(tool) is not None, f"{tool} is not on PATH"

    unit_names = shipped_units()
    assert unit_names, "no shipped units found -- the glob in shipped_units() is broken"

    failures = []
    for unit in unit_names:
        verify = subprocess.run(
            ["systemd-analyze", "verify", f"--root={rootfs}", "--recursive-errors=no", unit],
            capture_output=True,
            text=True,
            check=False,
        )
        if verify.returncode != 0:
            failures.append(f"{unit}: verify exited {verify.returncode}: {verify.stdout}{verify.stderr}")
            continue

        enabled = subprocess.run(
            ["systemctl", f"--root={rootfs}", "is-enabled", unit],
            capture_output=True,
            text=True,
            check=False,
        )
        # A unit with no [Install] reports "static", not "enabled" -- both pass. Known
        # limit: is-enabled matches the .wants/.requires entry by name, never its target.
        state = enabled.stdout.strip()
        if state not in ("enabled", "static"):
            failures.append(f"{unit}: is-enabled reported {state!r} (rc {enabled.returncode})")

    assert failures == [], "\n".join(failures)


MANIFEST_OTHER = "unrelated-a armv6 1.0\nunrelated-b armv6 2.0\n"


def test_units_whose_recipe_package_is_in_the_manifest_are_expected() -> None:
    """A unit whose recipe's package is installed must be in the rootfs, whichever way its recipe file is named."""
    units = {"a.service": ["foo_1.0.bb"], "b.service": ["bar_git.bb"], "c.timer": ["baz.bb"]}
    manifest = "foo armv6 1.0\nbar armv6 git\nbaz armv6 r0\n"

    assert expected_units(units, manifest) == {"a.service", "b.service", "c.timer"}


def test_units_whose_recipe_package_is_not_in_the_manifest_are_exempt() -> None:
    """A unit whose recipe package this image does not install is not checked, whatever its recipe file name."""
    units = {"a.service": ["foo_1.0.bb"], "b.service": ["bar_git.bb"], "c.timer": ["baz.bb"]}

    assert expected_units(units, MANIFEST_OTHER) == set()


def test_units_of_a_bbappend_only_directory_are_always_expected() -> None:
    """A directory with no `.bb` file has no package to find absent, so its unit is expected."""
    assert expected_units({"w.service": []}, MANIFEST_OTHER) == {"w.service"}
