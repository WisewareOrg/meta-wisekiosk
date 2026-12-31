"""Host suite: every unit this layer ships verifies and is enabled the way systemd reads it.

systemd-analyze verify and systemctl is-enabled read the unpacked rootfs directly.
--recursive-errors=no is load-bearing: without it, verify fails a unit over a
generator-produced dependency (data.mount, from /etc/fstab) that a static extracted tree
never has, even though the named unit itself is fine. --man=no: a unit's man pages would be looked up on the
machine running the test, not in the image.
"""

import configparser
import glob
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

import just_values
import pytest

ROOT = Path(__file__).resolve().parent.parent.parent


def recipe_units() -> dict[str, list[str]]:
    """Map each service, timer or path file this layer's recipes ship to the `.bb` files of its recipe directory.

    Returns:
        Unit basename to `.bb` file names; empty for a directory with only `.bbappend` files.
    """
    layer = ROOT / "meta-wisekiosk"
    units = {}
    for pattern in ("*.service", "*.timer", "*.path"):
        for match in glob.glob(str(layer / "recipes-*" / "**" / pattern), recursive=True):
            category, recipe = Path(match).relative_to(layer).parts[:2]
            units[Path(match).name] = [bb.name for bb in (layer / category / recipe).glob("*.bb")]
    return units


def expected_units(units: Mapping[str, Sequence[str]], manifest: str) -> set[str]:
    """Pick the units the built image must hold.

    A unit is exempt only when its recipe directory has `.bb` files and none of their recipe names is a
    package in the manifest; a directory with only `.bbappend` files is always expected.

    Args:
        units: unit basename to the `.bb` file names of its recipe directory.
        manifest: the build's `.rootfs.manifest`, one `<package> <arch> <version>` per line.

    Returns:
        The expected unit basenames.
    """
    installed = {line.split()[0] for line in manifest.splitlines() if line.strip()}
    return {
        unit
        for unit, recipes in units.items()
        if not recipes or any(recipe.split("_")[0].removesuffix(".bb") in installed for recipe in recipes)
    }


def verify(rootfs: Path, unit: str) -> subprocess.CompletedProcess[str]:
    """Run `systemd-analyze verify` on a unit of the unpacked root filesystem.

    Args:
        rootfs: the unpacked root filesystem of the built image.
        unit: the unit's name.

    Returns:
        How it ended.
    """
    return subprocess.run(
        ["systemd-analyze", "verify", "--man=no", f"--root={rootfs}", "--recursive-errors=no", unit],
        capture_output=True,
        text=True,
        check=False,
    )


def drop_in_settings(rootfs: Path, unit: str) -> dict[tuple[str, str], str]:
    """Read what a unit's drop-ins in `/etc/systemd/system` set.

    Args:
        rootfs: the unpacked root filesystem of the built image.
        unit: the unit's name.

    Returns:
        Each section and key to its value; empty if the unit has no drop-in there.
    """
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = lambda optionstr: optionstr  # systemd's keys are case-sensitive
    parser.read(sorted((rootfs / "etc/systemd/system" / f"{unit}.d").glob("*.conf")))
    return {(section, key): value for section in parser.sections() for key, value in parser.items(section)}


def test_units_verify_and_are_enabled(rootfs: Path) -> None:
    """Every unit the built image installs passes `systemd-analyze verify` and reports enabled or static.

    Args:
        rootfs: the unpacked root filesystem of the built image.
    """
    for tool in ("systemd-analyze", "systemctl"):
        assert shutil.which(tool) is not None, f"{tool} is not on PATH"

    manifest = Path(just_values.evaluate("rootfs-manifest")).read_text()
    assert "kiosk-session " in manifest, "the manifest does not list kiosk-session; it is not this image's manifest"
    unit_names = sorted(expected_units(recipe_units(), manifest))
    assert unit_names, "no expected units found -- the glob in recipe_units() is broken"

    failures = []
    for unit in unit_names:
        verified = verify(rootfs, unit)
        if verified.returncode != 0:
            failures.append(f"{unit}: verify exited {verified.returncode}: {verified.stdout}{verified.stderr}")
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


@pytest.mark.parametrize(
    ("unit", "limits"),
    [
        pytest.param(
            "emergency.service",
            {("Unit", "FailureAction"): "reboot", ("Service", "RuntimeMaxSec"): "5min"},
            id="emergency.service",
        ),
        pytest.param(
            "boot-complete.target",
            {("Unit", "JobTimeoutSec"): "10min", ("Unit", "JobTimeoutAction"): "reboot"},
            id="boot-complete.target",
        ),
    ],
)
def test_a_start_that_stops_restarts_the_board(rootfs: Path, unit: str, limits: dict[tuple[str, str], str]) -> None:
    """A start that stops in the emergency shell, or on a job that never finishes, is limited, then restarts the board.

    It serves SRS023: an image that can no longer start gives way only once its stopped start has become a
    restart. That systemd acts on the limits is not shown here, only that it accepts them.

    The values repeat the drop-ins' own on purpose: the design chose them against how long a real start takes, so
    changing one takes a change here too.

    Args:
        rootfs: the unpacked root filesystem of the built image.
        unit: the unit that holds the limit.
        limits: each section and key its drop-ins must set, to its value.
    """
    settings = drop_in_settings(rootfs, unit)
    verified = verify(rootfs, unit)

    assert settings.items() >= limits.items(), f"{unit}'s drop-ins set {settings}, not {limits}"
    assert verified.returncode == 0, f"{unit}: verify exited {verified.returncode}: {verified.stdout}{verified.stderr}"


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
